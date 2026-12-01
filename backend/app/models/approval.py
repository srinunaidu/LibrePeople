"""Shared approval record: one queue driving leave (5.3) and time (5.4).

Why one record
--------------
Leave approvals, timesheet approvals and (later) expense approvals used to
live on their own endpoints with their own authority checks. A per-module
approve path is a bypass waiting to happen: the decision is recorded in two
places, or in none, and the domain row (leave request, timesheet) drifts
apart from the decision that supposedly drove it.

The shared record fixes the shape of every decision:

* ``subject_type`` in {leave_request, timesheet, expense} and ``subject_id``
  say *what* is decided. ``expense`` is accepted by the schema but no
  expense queue UI or expense decision path is built in this tier.
* ``status`` in {pending, approved, rejected}; a note is required on
  rejection; ``acted_at`` records when the decision happened and
  ``approver_id`` records who made it.
* The decision and the domain update happen in the same commit, so the
  queue and the underlying request can never diverge.

Authority (fail-closed)
-----------------------
An approver is the employee's manager (direct or transitive reporting line)
or HR/SuperAdmin (global roles, mirroring the visibility model), or somebody
holding an active delegation from a person who could approve. Anything else
— an out-of-range delegation, an expired delegation, a manager outside the
reporting line — is refused with 403. There is no fallback that approves.

No-bypass
---------
The per-module endpoints (leave approve/reject, timesheet approve/return,
correction approve/reject) do not decide on their own: they resolve the
pending shared row and decide through this module. Deciding without a
pending shared row is refused, so no private approve path can move a domain
row silently.
"""
from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    Enum as SQLEnum,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base


class ApprovalSubject(str, enum.Enum):
    """What the approval decides. Expense is schema-accepted only (tier 1)."""

    LEAVE_REQUEST = "leave_request"
    TIMESHEET = "timesheet"
    EXPENSE = "expense"


class ApprovalStatus(str, enum.Enum):
    """Lifecycle of a shared approval. Terminal states are final."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Approval(Base):
    """One decision about one subject, and the audit of that decision."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    tenant_id: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    subject_type: Mapped[ApprovalSubject] = mapped_column(
        SQLEnum(ApprovalSubject), nullable=False, index=True
    )
    subject_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    status: Mapped[ApprovalStatus] = mapped_column(
        SQLEnum(ApprovalStatus), nullable=False, default=ApprovalStatus.PENDING
    )
    # Required when the decision is a rejection (or a return).
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approver_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    # Who triggered the decision request (submitter). Informational.
    requester_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    # The delegation this decision was made under, if any.
    delegation_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("approval_delegations.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ApprovalDelegation(Base):
    """A date-ranged grant of approval authority.

    The delegator must themselves be able to approve the target (a manager
    of the employee, or HR/SuperAdmin). The delegate may then decide exactly
    what the delegator could decide, only between ``start_date`` and
    ``end_date`` inclusive, and only while ``is_active``. Anything outside
    the range fails closed.
    """

    __tablename__ = "approval_delegations"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    tenant_id: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    delegator_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    delegate_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    scope_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
