"""The shared approval queue (§5.7): one list driving leave + timesheets.

* ``GET /queue`` lists ``leave_request`` and ``timesheet`` subjects with
  age-days computed from created-at. No expense queue UI in this tier.
* ``POST /{id}/approve`` / ``POST /{id}/reject`` decide through the shared
  service: the queue update and the domain update commit together, so the
  two can never diverge. A note is required on rejection.
* ``POST /by-subject/...`` lets row buttons (Leave, TimeAttendance) decide
  without knowing the queue row id — the same service, the same guards.
* ``/delegations`` manages date-range delegation. Out-of-range or
  non-delegate decisions fail closed (403). No-bypass: deciding without a
  pending shared row is refused (422).
"""
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    MANAGER_ROLES,
    WORKFORCE_ROLES,
    get_db,
    require_roles,
    tenant_id_for,
)
from app.core.audit import record_audit
from app.core.errors import ApiError, ErrorCategory, conflict, forbidden, validation
from app.core.visibility import resolve_visible_employee_ids
from app.models.approval import Approval, ApprovalStatus, ApprovalSubject
from app.models.user import User
from app.schemas.approval import (
    ApprovalBySubjectIn,
    ApprovalDecideIn,
    ApprovalOut,
    DelegationCreate,
    DelegationOut,
)
from app.services import approval as service

router = APIRouter()


def _translate(exc: Exception) -> HTTPException:
    """Map the shared service errors onto the failure envelope."""
    if isinstance(exc, service.NotAuthorized):
        return forbidden(str(exc))
    if isinstance(exc, service.NoPendingApproval):
        return validation("approval_required", str(exc))
    if isinstance(exc, service.NoteRequired):
        return validation("approval_note_required", str(exc))
    if isinstance(exc, service._InsufficientBalance):
        return ApiError(
            "leave_insufficient_balance", str(exc), category=ErrorCategory.PERMISSION
        )
    if isinstance(exc, service.InvalidApprovalTransition):
        return conflict("invalid_state_transition", str(exc))
    if isinstance(exc, service.SubjectNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, service.SubjectNotSupported):
        return validation("subject_not_supported", str(exc))
    if isinstance(exc, service.ApprovalError):
        return validation("approval_error", str(exc))
    raise exc


def _subject_type(value: str) -> ApprovalSubject | str:
    """Resolve a by-subject path segment.

    ``time_correction`` is decision-only: corrections are sub-timesheet
    fixes with no queue row, but their approve/reject still routes through
    the shared authority/note rules. The Approval record enum stays
    {leave_request, timesheet, expense}.
    """
    if value == "time_correction":
        return "time_correction"
    try:
        return ApprovalSubject(value)
    except ValueError:
        raise validation(
            "subject_not_supported", f"unknown subject type {value!r}"
        )


def _queue_row(db: Session, row: Approval, user: User) -> ApprovalOut:
    try:
        employee_id = service.subject_employee_id(db, row.subject_type, row.subject_id)
    except service.ApprovalError:
        employee_id = None
    delegated = False
    if user.role not in service.GLOBAL_APPROVER_ROLES and employee_id is not None:
        if not (user.employee_id and service.is_manager_of(db, user.employee_id, employee_id)):
            delegated = service.find_active_delegation(db, user, employee_id) is not None
    return ApprovalOut(
        id=row.id,
        subject_type=row.subject_type,
        subject_id=row.subject_id,
        status=row.status,
        note=row.note,
        acted_at=row.acted_at,
        approver_id=row.approver_id,
        delegation_id=row.delegation_id,
        created_at=row.created_at,
        age_days=service.queue_age_days(row),
        employee_id=employee_id,
        summary=service.subject_summary(db, row.subject_type, row.subject_id),
        delegated=delegated,
    )


# --- Queue ----------------------------------------------------------------- #


@router.get("/queue", response_model=list[ApprovalOut], operation_id="approvalsListQueue")
def list_queue(
    status: Optional[str] = Query(default="pending"),
    subject_type: Optional[str] = Query(default=None),
    employee_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    """The single approval queue: leave + timesheet subjects with age-days.

    Scoped to the caller's visibility (reporting line for managers, self
    for associates, everything for HR). Age-days is notify-only: no
    timers, no auto-escalation in this tier.
    """
    query = db.query(Approval)
    if subject_type:
        query = query.filter(Approval.subject_type == _subject_type(subject_type))
    else:
        # No expense queue UI in this tier: the queue lists leave + timesheet.
        query = query.filter(
            Approval.subject_type.in_(
                [ApprovalSubject.LEAVE_REQUEST, ApprovalSubject.TIMESHEET]
            )
        )
    if status:
        try:
            query = query.filter(Approval.status == ApprovalStatus(status))
        except ValueError:
            raise validation("approval_error", f"unknown status {status!r}")
    rows = query.order_by(Approval.created_at.asc(), Approval.id.asc()).all()

    visible = resolve_visible_employee_ids(db, current_user)
    out: list[ApprovalOut] = []
    for row in rows:
        item = _queue_row(db, row, current_user)
        if employee_id is not None and item.employee_id != employee_id:
            continue
        if visible is not None and (
            item.employee_id is None or item.employee_id not in visible
        ):
            continue
        out.append(item)
    return out


def _decide_row(
    db: Session,
    row: Approval,
    approved: bool,
    user: User,
    note: Optional[str],
    action: str,
) -> ApprovalOut:
    try:
        decided, _ = service.decide(db, row, approved=approved, user=user, note=note)
    except Exception as exc:
        raise _translate(exc)
    record_audit(
        db, user, action, "Approval", decided.id,
        details=f"{decided.subject_type.value} #{decided.subject_id} → {decided.status.value}",
    )
    db.commit()
    db.refresh(decided)
    return _queue_row(db, decided, user)


def _decide_correction_row(
    db: Session,
    correction_id: int,
    approved: bool,
    user: User,
    note: Optional[str],
    action: str,
) -> Any:
    try:
        correction, _ = service.decide_correction(
            db, correction_id, approved=approved, user=user, note=note
        )
    except Exception as exc:
        raise _translate(exc)
    record_audit(
        db, user, action, "TimeCorrectionRequest", correction.id,
        details=f"correction #{correction.id} → {correction.status}",
    )
    db.commit()
    db.refresh(correction)
    from app.schemas.time_attendance import TimeCorrectionOut

    return TimeCorrectionOut.model_validate(correction)


@router.post("/{approval_id}/approve", response_model=ApprovalOut, operation_id="approvalsApprove")
def approve(
    approval_id: int,
    payload: ApprovalDecideIn | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    row = db.query(Approval).filter(Approval.id == approval_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Approval not found")
    return _decide_row(
        db, row, True, current_user, (payload.note if payload else None), "approve_decision"
    )


@router.post("/{approval_id}/reject", response_model=ApprovalOut, operation_id="approvalsReject")
def reject(
    approval_id: int,
    payload: ApprovalDecideIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    row = db.query(Approval).filter(Approval.id == approval_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Approval not found")
    return _decide_row(db, row, False, current_user, payload.note, "reject_decision")


@router.post(
    "/by-subject/{subject_type}/{subject_id}/approve",
    operation_id="approvalsApproveBySubject",
)
def approve_by_subject(
    subject_type: str,
    subject_id: int,
    payload: ApprovalBySubjectIn | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    stype = _subject_type(subject_type)
    if stype == "time_correction":
        return _decide_correction_row(
            db, subject_id, True, current_user,
            (payload.note if payload else None), "approve_correction",
        )
    if stype not in service.DECIDABLE_SUBJECTS:
        raise _translate(service.SubjectNotSupported(f"no queue decision path for {stype}"))
    row = service.get_pending_approval(db, stype, subject_id)
    if row is None:
        raise _translate(service.NoPendingApproval(
            "no pending approval for this subject: submit it before deciding"
        ))
    return _decide_row(
        db, row, True, current_user, (payload.note if payload else None), "approve_decision"
    )


@router.post(
    "/by-subject/{subject_type}/{subject_id}/reject",
    operation_id="approvalsRejectBySubject",
)
def reject_by_subject(
    subject_type: str,
    subject_id: int,
    payload: ApprovalBySubjectIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    stype = _subject_type(subject_type)
    if stype == "time_correction":
        return _decide_correction_row(
            db, subject_id, False, current_user, payload.note, "reject_correction"
        )
    if stype not in service.DECIDABLE_SUBJECTS:
        raise _translate(service.SubjectNotSupported(f"no queue decision path for {stype}"))
    row = service.get_pending_approval(db, stype, subject_id)
    if row is None:
        raise _translate(service.NoPendingApproval(
            "no pending approval for this subject: submit it before deciding"
        ))
    return _decide_row(db, row, False, current_user, payload.note, "reject_decision")


# --- Delegations ------------------------------------------------------------ #


@router.get("/delegations", response_model=list[DelegationOut], operation_id="approvalsListDelegations")
def list_delegations(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    """Delegations the caller granted or received (HR sees all)."""
    query = db.query(service.ApprovalDelegation)
    if current_user.role not in ("SuperAdmin", "HR"):
        query = query.filter(
            (service.ApprovalDelegation.delegator_id == current_user.id)
            | (service.ApprovalDelegation.delegate_id == current_user.id)
        )
    return query.order_by(service.ApprovalDelegation.id.desc()).all()


@router.post("/delegations", response_model=DelegationOut, status_code=201, operation_id="approvalsCreateDelegation")
def create_delegation(
    payload: DelegationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*MANAGER_ROLES)),
) -> Any:
    try:
        row = service.create_delegation(
            db,
            delegator=current_user,
            delegate_id=payload.delegate_id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            scope_note=payload.scope_note,
            tenant_id=tenant_id_for(db),
        )
    except Exception as exc:
        raise _translate(exc)
    record_audit(db, current_user, "create_delegation", "ApprovalDelegation", row.id)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/delegations/{delegation_id}", operation_id="approvalsRevokeDelegation")
def revoke_delegation(
    delegation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WORKFORCE_ROLES)),
) -> Any:
    try:
        row = service.revoke_delegation(db, delegation_id, current_user)
    except Exception as exc:
        raise _translate(exc)
    record_audit(db, current_user, "revoke_delegation", "ApprovalDelegation", row.id)
    db.commit()
    return {"msg": "revoked"}
