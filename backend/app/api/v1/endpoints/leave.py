"""The leave endpoints: types, balances, the ledger, the requests, the reports.

The balance is derived from the ledger, so the balance endpoints read the
ledger's sum and say whether the cached columns agree with it. The ledger
itself is a history of a person's leave, which is more sensitive than the
balance: it is scoped to the roles that may see leave and to the records the
caller may see, and it carries no reason and no diagnosis.
"""
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    ADMIN_ROLES,
    ALL_ROLES,
    MANAGER_ROLES,
    REPORTS_ROLES,
    WORKFORCE_ROLES,
    get_db,
    require_roles,
    tenant_id_for,
)
from app.core.tenancy import tenant_matches
from app.core.audit import record_audit
from app.core.errors import conflict, forbidden, validation
from app.core.visibility import (
    ensure_can_view_employee,
    ensure_can_view_employee_or_403,
    resolve_visible_employee_ids,
)
from app.crud import crud_leave as crud
from app.crud.crud_employee import get_employee
from app.jobs.queue import JobQueueService
from app.models.approval import ApprovalSubject
from app.models.job_queue import JobType
from app.models.user import User
from app.schemas.leave import (
    AccrualRunOut,
    AccrualRunRequest,
    EntitlementCreate,
    LeaveBalanceOut,
    LeaveDecisionIn,
    LeaveLedgerEntryOut,
    LeavePayrollInputOut,
    LeaveReconciliationOut,
    LeaveReconciliationSummary,
    LeaveRequestCreate,
    LeaveRequestOut,
    LeaveTypeCreate,
    LeaveTypeOut,
    LeaveTypeUpdate,
    ManualGrantCreate,
    ManualGrantOut,
)
from app.services import leave as ledger
from app.services import approval as approvals
from app.services import notifications as notify

router = APIRouter()


def _notify_leave(db: Session, employee_id: int, notification_type: str,
                  category: str, title: str, message: str,
                  request_id: int) -> None:
    """Notify the employee behind a leave request, if they have a login.

    The emission is best-effort by design: resolving nobody (no linked
    user) or an opted-out recipient yields no row and never fails the
    leave decision it accompanies.
    """
    recipient = notify.user_id_for_employee(db, employee_id)
    if recipient is None:
        return
    notify.emit(
        db,
        recipient_user_id=recipient,
        title=title,
        message=message,
        notification_type=notification_type,
        category=category,
        entity_type="leave_request",
        entity_id=request_id,
    )


# --- Leave types ------------------------------------------------------------ #

@router.get("/types", response_model=list[LeaveTypeOut], operation_id="leaveListTypes")
def list_types(
    active_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
) -> Any:
    return crud.get_leave_types(db, active_only=active_only)


@router.post("/types", response_model=LeaveTypeOut, status_code=201, operation_id="leaveCreateLeavetypes")
def create_type(
    payload: LeaveTypeCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
) -> Any:
    if crud.get_leave_type_by_code(db, payload.code):
        raise HTTPException(status_code=400, detail="Leave type code already exists")
    leave_type = crud.create_leave_type(db, payload)
    record_audit(db, current_user, "create_leave_type", "LeaveType", leave_type.id)
    db.commit()
    return leave_type


@router.put("/types/{leave_type_id}", response_model=LeaveTypeOut, operation_id="leaveUpdateLeavetypes")
def update_type(
    leave_type_id: int,
    payload: LeaveTypeUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
) -> Any:
    leave_type = crud.get_leave_type(db, leave_type_id)
    if not leave_type:
        raise HTTPException(status_code=404, detail="Leave type not found")
    leave_type = crud.update_leave_type(db, leave_type, payload)
    record_audit(db, current_user, "update_leave_type", "LeaveType", leave_type.id)
    db.commit()
    return leave_type


# --- Balances --------------------------------------------------------------- #

@router.get("/balances", response_model=list[LeaveBalanceOut], operation_id="leaveGetBalances")
def list_balances(
    employee_id: int | None = None,
    year: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    """Leave balances, scoped to the caller's visibility.

    ``available_days`` is the derived balance: the sum of the signed ledger
    rows. ``cached_available_days`` is what the balance row's own columns
    add up to, so a client can see whether the two agree.
    """
    rows = crud.get_balances(db, employee_id=employee_id, year=year)
    tenant_id = tenant_id_for(db)
    if tenant_id is not None:
        rows = [
            row
            for row in rows
            if tenant_matches(getattr(row["balance"], "tenant_id", None), tenant_id)
        ]
    visible = resolve_visible_employee_ids(db, current_user)
    allowed = [
        row["balance"]
        for row in rows
        if visible is None or row["balance"].employee_id in visible
    ]
    derived = ledger.derived_sums(db, [balance.id for balance in allowed])

    out = []
    for r in rows:
        balance = r["balance"]
        if visible is not None and balance.employee_id not in visible:
            continue
        out.append(
            LeaveBalanceOut(
                id=balance.id,
                employee_id=balance.employee_id,
                leave_type_id=balance.leave_type_id,
                entitlement_year=balance.entitlement_year,
                entitled_days=balance.entitled_days,
                carried_over_days=balance.carried_over_days,
                used_days=balance.used_days,
                available_days=float(derived.get(balance.id, 0)),
                cached_available_days=float(balance.available_days),
                leave_type_name=r["leave_type_name"],
            )
        )
    return out


@router.get("/balances/{employee_id}/ledger", response_model=list[LeaveLedgerEntryOut], operation_id="leaveGetBalanceLedger")
def read_ledger(
    employee_id: int,
    leave_type_id: int | None = None,
    year: int | None = None,
    from_: date | None = Query(None, alias="from"),
    to: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    """The ledger of one employee's leave, oldest first.

    Every row carries the balance after the movement, so the balance can be
    recomputed from the ledger alone. The rows are never edited and never
    deleted: a correcting movement is appended.
    """
    ensure_can_view_employee(db, current_user, employee_id)
    rows = crud.get_balances(db, employee_id=employee_id, year=year)
    out: list[dict] = []
    for r in rows:
        balance = r["balance"]
        if leave_type_id is not None and balance.leave_type_id != leave_type_id:
            continue
        out.extend(ledger.ledger_view(ledger.ledger_rows(db, balance)))
    if from_ is not None:
        out = [
            row
            for row in out
            if row["created_at"] and row["created_at"].date() >= from_
        ]
    if to is not None:
        out = [
            row
            for row in out
            if row["created_at"] and row["created_at"].date() <= to
        ]
    return out


# --- Reports ---------------------------------------------------------------- #

@router.get("/reconciliation", response_model=LeaveReconciliationOut, operation_id="leaveGetReconciliation")
def reconciliation(
    year: int | None = None,
    employee_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*MANAGER_ROLES)),
) -> Any:
    """The balances of this deployment against the ledgers that explain them.

    The report is about people, so it is limited to the roles that may see
    leave, to the records the caller may see, and it carries the numbers
    that disagree and nothing else: no reason, no description, no diagnosis.
    """
    visible = resolve_visible_employee_ids(db, current_user)
    employee_ids = None if visible is None else visible
    if employee_id is not None:
        ensure_can_view_employee_or_403(db, current_user, employee_id)
        employee_ids = {employee_id}

    rows = ledger.reconcile(db, employee_ids=employee_ids, year=year)
    summary = LeaveReconciliationSummary(
        balances=len(rows),
        in_sync=sum(1 for row in rows if row["state"] == ledger.IN_SYNC),
        out_of_sync=sum(1 for row in rows if row["state"] == ledger.OUT_OF_SYNC),
        no_ledger=sum(1 for row in rows if row["state"] == ledger.NO_LEDGER),
        difference_days=round(sum(row["difference_days"] for row in rows), 2),
    )
    return LeaveReconciliationOut(year=year, rows=rows, summary=summary)


@router.get("/payroll-input", response_model=LeavePayrollInputOut, operation_id="leaveGetPayrollInput")
def payroll_input(
    period_start: date,
    period_end: date,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*REPORTS_ROLES)),
) -> Any:
    """The approved leave of a period, quantified, for the payroll lane.

    The quantity is the leave that falls inside the period, so leave that
    straddles two periods is split between them. This is the leave lane's
    half of ``LV-05``; the other half is the payroll lane's.
    """
    if period_end < period_start:
        raise validation(
            "validation_error", "period_end must not be before period_start"
        )
    entries = ledger.approved_leave_for_period(db, period_start, period_end)
    total = sum(entry["quantity_days"] for entry in entries)
    return LeavePayrollInputOut(
        period_start=period_start,
        period_end=period_end,
        entries=entries,
        total_days=round(total, 2),
    )


@router.post("/entitlements", status_code=201, operation_id="leaveCreateLeaveentitlements")
def assign_entitlements(
    payload: EntitlementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
) -> Any:
    created = crud.assign_entitlements(db, payload)
    record_audit(
        db,
        current_user,
        "assign_leave_entitlements",
        "LeaveBalance",
        None,
        details=f"{len(created)} balances for {payload.entitlement_year}",
    )
    db.commit()
    return {"created": len(created)}


@router.post("/accrual/run", response_model=AccrualRunOut, status_code=202, operation_id="leaveRunAccrual")
def run_accrual(
    payload: AccrualRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
) -> Any:
    """Enqueue one month's leave accrual (and the January carry-over).

    The work runs on the job queue — the worker picks up the
    ``leave_accrual`` type generically — so this call only queues it and
    answers with the job. Enqueuing the same ``(year, month)`` twice is a
    no-op: the queue returns the job that already succeeded.
    """
    job = JobQueueService(db).enqueue(
        JobType.LEAVE_ACCRUAL,
        {
            "year": payload.year,
            "month": payload.month,
            "leave_type_id": payload.leave_type_id,
            "created_by": current_user.id,
        },
    )
    record_audit(
        db,
        current_user,
        "run_leave_accrual",
        "JobQueue",
        job.id,
        details=f"accrual for {payload.year}-{payload.month:02d}",
    )
    db.commit()
    db.refresh(job)
    return {"job_id": job.id, "job_type": job.job_type, "state": job.state}


# --- Requests --------------------------------------------------------------- #

@router.get("/requests", response_model=list[LeaveRequestOut], operation_id="leaveListRequests")
def list_requests(
    employee_id: int | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    """Leave requests, scoped to the caller's visibility.

    Previously any authenticated user could pass no filter and read every
    colleague's leave requests and reasons.
    """
    from app.core.visibility import apply_visibility
    from app.models.leave import LeaveRequest

    query = db.query(LeaveRequest)
    query = apply_visibility(query, LeaveRequest.employee_id, current_user, db)
    if employee_id is not None:
        query = query.filter(LeaveRequest.employee_id == employee_id)
    if status:
        query = query.filter(LeaveRequest.status == status)
    return query.order_by(LeaveRequest.id.desc()).all()


@router.post("/requests", response_model=LeaveRequestOut, status_code=201, operation_id="leaveCreateRequest")
def create_request(
    payload: LeaveRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    if not get_employee(db, payload.employee_id):
        raise HTTPException(status_code=404, detail="Employee not found")
    try:
        request = crud.create_request(db, payload)
    except crud.OverlappingRequest as exc:
        raise conflict("leave_overlap", str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # Every request is born with its shared decision row (one queue, §5.7):
    # the approve/reject endpoints decide through it, never on their own.
    approval = approvals.get_or_create_approval(
        db,
        ApprovalSubject.LEAVE_REQUEST,
        request.id,
        requester_id=current_user.id,
        tenant_id=tenant_id_for(db),
    )
    request.approval_id = approval.id
    db.add(request)
    record_audit(db, current_user, "create_leave_request", "LeaveRequest", request.id)
    # The requester gets a receipt: their request is in the queue. Looked up
    # through the linked login, so an employee without one simply gets none.
    _notify_leave(db, request.employee_id, "info", "leave",
                  f"Leave request #{request.id} received",
                  f"Your leave request for {request.start_date.isoformat()} to "
                  f"{request.end_date.isoformat()} is pending approval.",
                  request.id)
    db.commit()
    db.refresh(request)
    return request


@router.post("/requests/{request_id}/approve", response_model=LeaveRequestOut, operation_id="leaveApproveRequest")
def approve_request(
    request_id: int,
    payload: LeaveDecisionIn | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*MANAGER_ROLES)),
) -> Any:
    """Approve a leave request through the shared approval record (FN-01).

    The hardcoded per-module path is gone: the pending shared row is
    resolved and decided via the approval service, which enforces
    manager-line/HR/delegation authority (403 fail-closed), applies the
    balance exactly once, and commits the queue row and the request
    together. Deciding without a pending shared row is refused (422).
    """
    from app.core.errors import ApiError, ErrorCategory

    request = crud.get_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Leave request not found")
    # Authority is the shared rule (manager line, HR, or active
    # delegation): a manager outside the reporting line fails here, while
    # a delegate with no reporting line still passes — visibility alone
    # would wrongly refuse the delegate.
    try:
        approvals.check_authority(db, current_user, request.employee_id)
    except approvals.NotAuthorized as exc:
        raise forbidden(str(exc))
    # Idempotent replay: an already-approved request returns its state
    # without touching the ledger again (balance-apply-once).
    if request.status == "Approved":
        return request
    approval = approvals.get_pending_approval(
        db, ApprovalSubject.LEAVE_REQUEST, request.id
    )
    if approval is None:
        # Self-heal for pre-queue rows that missed the backfill; anything
        # already decided without a pending row is not approved here.
        if request.status == "Pending":
            approval = approvals.get_or_create_approval(
                db, ApprovalSubject.LEAVE_REQUEST, request.id,
                requester_id=current_user.id, tenant_id=tenant_id_for(db),
            )
            request.approval_id = approval.id
            db.add(request)
        else:
            raise validation(
                "approval_required",
                "no pending approval for this request: submit it before deciding",
            )
    try:
        decided, _ = approvals.decide(
            db, approval, approved=True, user=current_user,
            note=(payload.note if payload else None),
        )
    except approvals._InsufficientBalance as exc:
        # The days do not exist: 403 insufficient-balance (criterion 2).
        record_audit(
            db,
            current_user,
            "leave_approval_refused_insufficient_balance",
            "LeaveRequest",
            request.id,
            details=str(exc),
        )
        db.commit()
        raise ApiError(
            "leave_insufficient_balance", str(exc),
            category=ErrorCategory.PERMISSION,
        )
    except approvals.InvalidApprovalTransition as exc:
        if "no leave balance" in str(exc).lower():
            # The days would be taken from nobody. The refusal is in the audit
            # trail, so the gap is visible rather than silent.
            record_audit(
                db,
                current_user,
                "leave_approval_without_entitlement",
                "LeaveRequest",
                request.id,
                details=(
                    f"No leave balance exists for employee {request.employee_id}, "
                    f"leave type {request.leave_type_id}, year {request.start_date.year}. "
                    f"The approval was refused and {request.working_days} day(s) "
                    f"were not taken."
                ),
            )
            db.commit()
            raise conflict("leave_no_entitlement", str(exc))
        raise conflict("invalid_state_transition", str(exc))
    except approvals.ApprovalError as exc:
        raise validation("approval_error", str(exc))
    request.approval_id = decided.id
    db.add(request)
    record_audit(db, current_user, "approve_leave_request", "LeaveRequest", request.id)
    # Decided, so the requester hears the outcome. A refusal above raises
    # before this line, which is what keeps refusals silent.
    _notify_leave(db, request.employee_id, "success", "leave",
                  f"Leave request #{request.id} approved",
                  f"Your leave request for {request.start_date.isoformat()} to "
                  f"{request.end_date.isoformat()} was approved.",
                  request.id)
    db.commit()
    db.refresh(request)
    return request


@router.post("/requests/{request_id}/reject", response_model=LeaveRequestOut, operation_id="leaveRejectRequest")
def reject_request(
    request_id: int,
    payload: LeaveDecisionIn | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*MANAGER_ROLES)),
) -> Any:
    """Reject a leave request through the shared approval record (FN-01).

    Same re-routing as approval; a note is mandatory on rejection and is
    stored on the shared record.
    """
    request = crud.get_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Leave request not found")
    try:
        approvals.check_authority(db, current_user, request.employee_id)
    except approvals.NotAuthorized as exc:
        raise forbidden(str(exc))
    if request.status == "Rejected":
        return request
    approval = approvals.get_pending_approval(
        db, ApprovalSubject.LEAVE_REQUEST, request.id
    )
    if approval is None:
        if request.status == "Pending":
            approval = approvals.get_or_create_approval(
                db, ApprovalSubject.LEAVE_REQUEST, request.id,
                requester_id=current_user.id, tenant_id=tenant_id_for(db),
            )
            request.approval_id = approval.id
            db.add(request)
        else:
            raise validation(
                "approval_required",
                "no pending approval for this request",
            )
    try:
        decided, _ = approvals.decide(
            db, approval, approved=False, user=current_user,
            note=(payload.note if payload else None),
        )
    except approvals.NoteRequired as exc:
        raise validation("approval_note_required", str(exc))
    except approvals.InvalidApprovalTransition as exc:
        raise conflict("invalid_state_transition", str(exc))
    except approvals.ApprovalError as exc:
        raise validation("approval_error", str(exc))
    request.approval_id = decided.id
    db.add(request)
    record_audit(db, current_user, "reject_leave_request", "LeaveRequest", request.id)
    _notify_leave(db, request.employee_id, "warning", "leave",
                  f"Leave request #{request.id} rejected",
                  f"Your leave request for {request.start_date.isoformat()} to "
                  f"{request.end_date.isoformat()} was rejected.",
                  request.id)
    db.commit()
    db.refresh(request)
    return request


@router.post("/requests/{request_id}/cancel", response_model=LeaveRequestOut, operation_id="leaveCancelRequest")
def cancel_request(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    """Cancel a leave request under the cancel matrix.

    * Pending: the requester may cancel their own request (HR may cancel
      any pending request);
    * Approved: HR role only, and the cancellation is written as an audited
      cancel entry (the usage reversal plus an explicit audit row);
    * anything else is refused (403), and a non-pending/non-approved state
      is a 409.
    """
    request = crud.get_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Leave request not found")
    ensure_can_view_employee(db, current_user, request.employee_id)
    is_owner = bool(
        current_user.employee_id
        and current_user.employee_id == request.employee_id
    )
    is_hr = current_user.role in ADMIN_ROLES
    allow_approved = False
    if request.status == "Pending":
        if not (is_owner or is_hr):
            raise forbidden("only the requester or HR may cancel a pending request")
    elif request.status == "Approved":
        if not is_hr:
            raise forbidden("only HR may cancel an approved request")
        allow_approved = True
    try:
        request = crud.cancel_request(
            db, request, cancelled_by=current_user.id, allow_approved=allow_approved
        )
    except ledger.LedgerError as exc:
        db.rollback()
        raise conflict("leave_invalid_state_transition", str(exc))
    if allow_approved:
        # Audited cancel entry: the reversal row is the ledger history, and
        # this audit row is the who/when beside it.
        record_audit(
            db,
            current_user,
            "cancel_approved_leave_request",
            "LeaveRequest",
            request.id,
            details=(
                f"HR cancellation of approved request {request.id}: usage "
                f"reversed for employee {request.employee_id}."
            ),
        )
    record_audit(db, current_user, "cancel_leave_request", "LeaveRequest", request.id)
    db.commit()
    db.refresh(request)
    return request


@router.post(
    "/entitlements/manual-grant",
    response_model=ManualGrantOut,
    status_code=201,
    operation_id="leaveCreateManualGrant",
)
def manual_grant(
    payload: ManualGrantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
) -> Any:
    """Grant leave days as a manual ledger copy (FN-10).

    The only grant path in this tier — no accrual job or scheduler runs.
    The grant is flagged ``manual`` (reference type ``manual_grant``) so
    the ledger shows it as a manual copy beside policy accruals.
    """
    if not get_employee(db, payload.employee_id):
        raise HTTPException(status_code=404, detail="Employee not found")
    if not crud.get_leave_type(db, payload.leave_type_id):
        raise HTTPException(status_code=404, detail="Leave type not found")
    try:
        entry = crud.manual_grant(
            db,
            employee_id=payload.employee_id,
            leave_type_id=payload.leave_type_id,
            entitlement_year=payload.entitlement_year,
            days=payload.days,
            created_by=current_user.id,
            description=payload.description,
        )
    except ledger.LedgerError as exc:
        raise validation("manual_grant_invalid", str(exc))
    record_audit(
        db,
        current_user,
        "manual_grant_leave",
        "LeaveLedger",
        entry.id,
        details=(
            f"Manual grant (FN-10) of {payload.days} day(s) to employee "
            f"{payload.employee_id} for leave type {payload.leave_type_id} "
            f"in {payload.entitlement_year}."
        ),
    )
    db.commit()
    db.refresh(entry)
    balance = ledger.find_balance(
        db, payload.employee_id, payload.leave_type_id, payload.entitlement_year
    )
    running = float(ledger.derived_available_days(db, balance)) if balance else 0.0
    return ManualGrantOut(
        id=entry.id,
        balance_id=entry.balance_id,
        employee_id=entry.employee_id,
        leave_type_id=entry.leave_type_id,
        entitlement_year=entry.entitlement_year,
        entry_type=entry.entry_type.value,
        signed_days=float(entry.signed_days),
        reference_type=entry.reference_type,
        reference_id=entry.reference_id,
        description=entry.description,
        created_at=entry.created_at,
        running_balance=running,
        source="manual",
    )
