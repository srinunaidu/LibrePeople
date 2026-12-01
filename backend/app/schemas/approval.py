"""Shapes of the shared approval queue (§5.7).

The queue lists ``leave_request`` and ``timesheet`` subjects with the
decision record every criterion needs: subject type, status, the note
(required on rejection), when it was acted on, and who acted. ``expense``
is accepted as a subject type by the schema but no expense queue or
expense decision path exists in this tier.
"""
from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class ApprovalSubject(str, Enum):
    LEAVE_REQUEST = "leave_request"
    TIMESHEET = "timesheet"
    EXPENSE = "expense"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalOut(BaseModel):
    id: int
    subject_type: ApprovalSubject
    subject_id: int
    status: ApprovalStatus
    note: Optional[str] = None
    acted_at: Optional[datetime] = None
    approver_id: Optional[int] = None
    delegation_id: Optional[int] = None
    created_at: Optional[datetime] = None
    # Queue affordances: days since the decision was requested, the
    # employee behind the subject, and a short human summary.
    age_days: int = 0
    employee_id: Optional[int] = None
    summary: Optional[str] = None
    delegated: bool = False

    class Config:
        from_attributes = True


class ApprovalDecideIn(BaseModel):
    """Decide a queued approval. A note is required to reject/return."""

    note: Optional[str] = None


class ApprovalBySubjectIn(BaseModel):
    """Decide without knowing the queue row id (FE row buttons)."""

    note: Optional[str] = None


class DelegationCreate(BaseModel):
    delegate_id: int
    start_date: date
    end_date: date
    scope_note: Optional[str] = None


class DelegationOut(BaseModel):
    id: int
    delegator_id: int
    delegate_id: int
    start_date: date
    end_date: date
    is_active: bool = True
    scope_note: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True
