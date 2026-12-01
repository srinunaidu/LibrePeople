"""The shared approval service: one queue, one authority check, no bypass.

Every leave request (§5.3) and timesheet (§5.4) decision flows through here.
The endpoint layer resolves *what* is decided; this module answers *who may
decide it* and applies the decision together with the domain update in the
caller's transaction (nothing here commits).

Authority (fail-closed)
-----------------------
Allowed when any of these holds:

* the user is HR/SuperAdmin (global roles, mirroring visibility);
* the user's linked employee manages the subject employee (direct or
  transitive reporting line);
* the user holds an active delegation from somebody who could approve, and
  today falls inside the delegation's date range.

Anything else — an out-of-range or expired delegation, a manager outside
the reporting line, a user with no linked employee and no delegation —
raises :class:`NotAuthorized` (403). There is no fallback that approves.

Idempotency (balance-apply-once)
--------------------------------
Deciding an already-decided approval row is a no-op that returns the
current state: the ledger is never touched twice. The leave usage writer
additionally refuses to post a second usage row for the same request, so
even a racing double-click cannot double-apply the balance.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.approval import (
    Approval,
    ApprovalDelegation,
    ApprovalStatus,
    ApprovalSubject,
    utcnow,
)
from app.models.employee import Employee
from app.models.user import User

# Global roles inherit the visibility model's GLOBAL_ROLES: they may see
# and therefore decide every employee record.
GLOBAL_APPROVER_ROLES = ("SuperAdmin", "HR")

#: Subjects this tier decides. ``expense`` is schema-accepted but has no
#: decision path here (criterion 11: accepted by schema, no queue UI).
DECIDABLE_SUBJECTS = (ApprovalSubject.LEAVE_REQUEST, ApprovalSubject.TIMESHEET)


class ApprovalError(RuntimeError):
    """Base error for the shared approval service."""


class NotAuthorized(ApprovalError):
    """The user may not decide this subject (403, fail-closed)."""


class NoPendingApproval(ApprovalError):
    """No pending shared row exists: direct decide refused (422)."""


class NoteRequired(ApprovalError):
    """A rejection/return without a note is refused (422)."""


class InvalidApprovalTransition(ApprovalError):
    """The domain row is not in a decidable state (409)."""


class SubjectNotSupported(ApprovalError):
    """The subject type has no decision path in this tier (422)."""


class SubjectNotFound(ApprovalError):
    """The subject row behind the approval is gone (404)."""


# --- Authority ------------------------------------------------------------- #


def management_chain(db: Session, employee_id: int) -> set[int]:
    """Employee ids above ``employee_id``, walking ``manager_id`` up."""
    chain: set[int] = set()
    seen = {employee_id}
    current = employee_id
    for _ in range(12):  # loop-protected, mirroring visibility.MAX_DEPTH
        row = db.query(Employee.manager_id).filter(Employee.id == current).first()
        manager_id = row[0] if row else None
        if not manager_id or manager_id in seen:
            break
        chain.add(manager_id)
        seen.add(manager_id)
        current = manager_id
    return chain


def is_manager_of(db: Session, approver_employee_id: int | None, target_employee_id: int) -> bool:
    """True when the approver sits above the target in the reporting line."""
    if not approver_employee_id or not target_employee_id:
        return False
    if approver_employee_id == target_employee_id:
        return False
    return approver_employee_id in management_chain(db, target_employee_id)


def _delegator_is_authorized(db: Session, delegator: User | None, employee_id: int) -> bool:
    if delegator is None:
        return False
    if delegator.role in GLOBAL_APPROVER_ROLES:
        return True
    return is_manager_of(db, delegator.employee_id, employee_id)


def find_active_delegation(
    db: Session, user: User, employee_id: int, today=None
) -> ApprovalDelegation | None:
    """The delegation letting ``user`` decide for ``employee_id``, if any."""
    from datetime import date as _date

    today = today or _date.today()
    rows = (
        db.query(ApprovalDelegation)
        .filter(
            ApprovalDelegation.delegate_id == user.id,
            ApprovalDelegation.is_active.is_(True),
            ApprovalDelegation.start_date <= today,
            ApprovalDelegation.end_date >= today,
        )
        .all()
    )
    for row in rows:
        if row.start_date and row.end_date and row.start_date > row.end_date:
            continue
        delegator = db.query(User).filter(User.id == row.delegator_id).first()
        if _delegator_is_authorized(db, delegator, employee_id):
            return row
    return None


def check_authority(
    db: Session, user: User, employee_id: int
) -> ApprovalDelegation | None:
    """Raise :class:`NotAuthorized` unless ``user`` may decide for the employee.

    Returns the delegation the decision rides on, or ``None`` when the user
    decides on their own authority (manager line or global role).
    """
    if user.role in GLOBAL_APPROVER_ROLES:
        return None
    if user.employee_id and is_manager_of(db, user.employee_id, employee_id):
        return None
    delegation = find_active_delegation(db, user, employee_id)
    if delegation is not None:
        return delegation
    raise NotAuthorized(
        "you may not decide for this employee: manager line, HR role or an "
        "active delegation is required"
    )


# --- Subjects -------------------------------------------------------------- #


def subject_employee_id(db: Session, subject_type: ApprovalSubject, subject_id: int) -> int:
    """The employee behind a subject, for authority scoping."""
    if subject_type == ApprovalSubject.LEAVE_REQUEST:
        from app.crud import crud_leave as crud

        row = crud.get_request(db, subject_id)
        if row is None:
            raise SubjectNotFound("leave request not found")
        return row.employee_id
    if subject_type == ApprovalSubject.TIMESHEET:
        from app.crud import crud_time_attendance as crud

        row = crud.get_timesheet(db, subject_id)
        if row is None:
            raise SubjectNotFound("timesheet not found")
        return row.employee_id
    raise SubjectNotSupported(f"no decision path for subject type {subject_type!r}")


def subject_summary(db: Session, subject_type: ApprovalSubject, subject_id: int) -> str:
    """A short human summary of the subject for the queue row."""
    try:
        if subject_type == ApprovalSubject.LEAVE_REQUEST:
            from app.crud import crud_leave as crud

            row = crud.get_request(db, subject_id)
            if row is None:
                return f"leave request #{subject_id} (missing)"
            return (
                f"Leave {row.start_date.isoformat()} → {row.end_date.isoformat()} "
                f"({row.working_days}d, {row.status})"
            )
        if subject_type == ApprovalSubject.TIMESHEET:
            from app.crud import crud_time_attendance as crud

            row = crud.get_timesheet(db, subject_id)
            if row is None:
                return f"timesheet #{subject_id} (missing)"
            return (
                f"Timesheet {row.period_start.isoformat()} → "
                f"{row.period_end.isoformat()} ({row.total_hours}h, {row.status})"
            )
    except Exception:
        pass
    return f"{subject_type.value} #{subject_id}"


def queue_age_days(approval: Approval, now: datetime | None = None) -> int:
    """Days since the decision was requested (notify-only, no timers)."""
    created = approval.created_at
    if created is None:
        return 0
    now = now or datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return max(0, (now - created).days)


# --- Lifecycle ------------------------------------------------------------- #


def get_pending_approval(
    db: Session, subject_type: ApprovalSubject, subject_id: int
) -> Approval | None:
    return (
        db.query(Approval)
        .filter(
            Approval.subject_type == subject_type,
            Approval.subject_id == subject_id,
            Approval.status == ApprovalStatus.PENDING,
        )
        .order_by(Approval.id.desc())
        .first()
    )


def get_or_create_approval(
    db: Session,
    subject_type: ApprovalSubject,
    subject_id: int,
    *,
    requester_id: int | None = None,
    tenant_id: str | None = None,
) -> Approval:
    """The pending shared row for a subject, created when missing.

    Called at submit/create time so every new domain row carries its
    decision row from birth. Nothing here commits; the caller owns the
    transaction.
    """
    if subject_type not in DECIDABLE_SUBJECTS:
        raise SubjectNotSupported(f"no decision path for subject type {subject_type!r}")
    existing = get_pending_approval(db, subject_type, subject_id)
    if existing is not None:
        return existing
    row = Approval(
        tenant_id=tenant_id,
        subject_type=subject_type,
        subject_id=subject_id,
        status=ApprovalStatus.PENDING,
        requester_id=requester_id,
    )
    db.add(row)
    db.flush()
    return row


def decide(
    db: Session,
    approval: Approval,
    *,
    approved: bool,
    user: User,
    note: str | None = None,
) -> tuple[Approval, bool]:
    """Decide a queued approval and update the domain row in one transaction.

    Returns ``(approval, changed)``. Re-deciding an already-decided row is
    an idempotent no-op (``changed=False``): the ledger and the domain row
    are never touched twice. Nothing here commits.
    """
    if approval.subject_type not in DECIDABLE_SUBJECTS:
        raise SubjectNotSupported(
            f"no decision path for subject type {approval.subject_type!r}"
        )
    if approval.status != ApprovalStatus.PENDING:
        return approval, False
    if not approved and not (note or "").strip():
        raise NoteRequired("a note is required to reject or return")

    employee_id = subject_employee_id(db, approval.subject_type, approval.subject_id)
    delegation = check_authority(db, user, employee_id)

    if approval.subject_type == ApprovalSubject.LEAVE_REQUEST:
        _apply_leave_decision(db, approval, approved=approved, user=user)
    else:
        _apply_timesheet_decision(db, approval, approved=approved, user=user)

    approval.status = (
        ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
    )
    approval.note = (note or "").strip() or None
    approval.acted_at = utcnow()
    approval.approver_id = user.id
    approval.delegation_id = delegation.id if delegation is not None else None
    db.add(approval)
    db.flush()
    return approval, True


def _apply_leave_decision(
    db: Session, approval: Approval, *, approved: bool, user: User
) -> None:
    from app.crud import crud_leave as crud
    from app.services import leave as ledger

    req = crud.get_request(db, approval.subject_id)
    if req is None:
        raise SubjectNotFound("leave request not found")
    if req.status == "Cancelled":
        raise InvalidApprovalTransition("a cancelled request cannot be decided")
    if approved:
        if req.status == "Approved":
            return  # converge: domain already there, ledger untouched
        if req.status != "Pending":
            raise InvalidApprovalTransition(
                f"only pending requests can be approved (request is '{req.status}')"
            )
        try:
            crud.decide_request(db, req, approved=True, decided_by=user.id)
        except ledger.NoLeaveBalance as exc:
            raise InvalidApprovalTransition(str(exc))
        except ledger.InsufficientLeaveBalance as exc:
            # Surfaces as 403 insufficient-balance at the endpoint layer:
            # the days do not exist, so refusing is not a conflict.
            raise _InsufficientBalance(str(exc))
    else:
        if req.status == "Rejected":
            return  # converge
        if req.status != "Pending":
            raise InvalidApprovalTransition(
                f"only pending requests can be rejected (request is '{req.status}')"
            )
        crud.decide_request(db, req, approved=False, decided_by=user.id)


class _InsufficientBalance(ApprovalError):
    """The balance cannot cover the request (403 insufficient-balance)."""


def _apply_timesheet_decision(
    db: Session, approval: Approval, *, approved: bool, user: User
) -> None:
    from app.crud import crud_time_attendance as crud

    sheet = crud.get_timesheet(db, approval.subject_id)
    if sheet is None:
        raise SubjectNotFound("timesheet not found")
    if approved:
        if sheet.status == "Approved":
            return  # converge
        if sheet.status != "Submitted":
            raise NoPendingApproval(
                "timesheet must be submitted before it can be approved: "
                "no shared approval row is pending"
            )
        crud.approve_timesheet_nocommit(db, sheet, user.id)
    else:
        if sheet.status == "Draft":
            return  # converge: already returned
        if sheet.status != "Submitted":
            raise InvalidApprovalTransition(
                f"only submitted timesheets can be returned (timesheet is '{sheet.status}')"
            )
        crud.return_timesheet_nocommit(db, sheet, user.id)


# --- Corrections (shared authority, no queue row) -------------------------- #
#
# Time corrections are sub-timesheet fixes, not queue subjects (the subject
# enum stays {leave_request, timesheet, expense}). Their approve/reject
# endpoints still route through this module so the same authority check,
# the same note-required-on-reject rule and the same acted-at audit apply.


def decide_correction(
    db: Session,
    correction_id: int,
    *,
    approved: bool,
    user: User,
    note: str | None = None,
) -> tuple[object, bool]:
    """Decide a time correction under the shared authority rules."""
    from app.crud import crud_time_attendance as crud

    correction = crud.get_correction(db, correction_id)
    if correction is None:
        raise SubjectNotFound("time correction not found")
    if correction.status != "Pending":
        # Preserve the endpoint's long-standing refusal: deciding a
        # non-pending correction is a 400, not a silent no-op.
        raise ValueError(
            f"Only pending corrections can be decided (correction is '{correction.status}')"
        )
    if not approved and not (note or "").strip():
        raise NoteRequired("a note is required to reject a correction")
    check_authority(db, user, correction.employee_id)
    if approved:
        crud.approve_correction(db, correction, user.id)
    else:
        crud.reject_correction(db, correction, user.id)
    correction.decision_note = (note or "").strip() or None
    db.add(correction)
    db.flush()
    return correction, True


# --- Delegations ----------------------------------------------------------- #


def create_delegation(
    db: Session,
    *,
    delegator: User,
    delegate_id: int,
    start_date,
    end_date,
    scope_note: str | None = None,
    tenant_id: str | None = None,
) -> ApprovalDelegation:
    """Grant ``delegate_id`` the delegator's approval authority for a range."""
    if start_date > end_date:
        raise ApprovalError("delegation start_date must not be after end_date")
    delegate = db.query(User).filter(User.id == delegate_id).first()
    if delegate is None:
        raise SubjectNotFound("delegate user not found")
    if delegate_id == delegator.id:
        raise ApprovalError("a user cannot delegate to themselves")
    row = ApprovalDelegation(
        tenant_id=tenant_id,
        delegator_id=delegator.id,
        delegate_id=delegate_id,
        start_date=start_date,
        end_date=end_date,
        is_active=True,
        scope_note=(scope_note or "").strip() or None,
    )
    db.add(row)
    db.flush()
    return row


def revoke_delegation(db: Session, delegation_id: int, user: User) -> ApprovalDelegation:
    """Deactivate a delegation. Delegator, delegate or HR may revoke."""
    row = (
        db.query(ApprovalDelegation)
        .filter(ApprovalDelegation.id == delegation_id)
        .first()
    )
    if row is None:
        raise SubjectNotFound("delegation not found")
    if not (
        user.id in (row.delegator_id, row.delegate_id)
        or user.role in GLOBAL_APPROVER_ROLES
    ):
        raise NotAuthorized("only the delegator, the delegate or HR may revoke")
    row.is_active = False
    db.add(row)
    db.flush()
    return row
