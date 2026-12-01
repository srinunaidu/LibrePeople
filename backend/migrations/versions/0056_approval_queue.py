"""Shared approval queue: approvals + delegation tables, FK links, backfill.

Revision ID: 0056_approval_queue
Revises: 0055_scim_external_id
Create Date: 2026-11-30

What this adds (Tier 1, human-approved — reviewer sign-off required)
--------------------------------------------------------------------
* ``approvals`` — the shared decision record (subject_type in
  {leave_request, timesheet, expense}, status in {pending, approved,
  rejected}, note, acted-at, approver, delegation link).
* ``approval_delegations`` — date-ranged grants of approval authority.
* Additive columns, all nullable: ``leave_requests.approval_id``,
  ``timesheets.approval_id``, plus ``time_correction_requests`` decision
  audit columns (``decision_note``, ``original_clock_in``,
  ``original_clock_out``).
* Backfill: existing pending/approved leave requests and submitted/
  approved timesheets get the shared rows they predate, so the queue and
  the domain rows start converged.

Expand-then-contract
--------------------
Pure expansion. It creates two tables, adds nullable columns and rows, and
changes no existing column or row. The downgrade drops the added columns
and tables. Do NOT apply without reviewer sign-off (Tier-1 gate 12):
until then the application self-heals at runtime (per-endpoint backfill)
and tests build the schema from ``Base.metadata``.

Reviewer sign-off: PENDING — migration written, not yet applied to any
shared database. See the Tier-1 gate note in the feature contract.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.migrations import (
    create_index_if_missing,
    drop_index_if_present,
)

revision = "0056_approval_queue"
down_revision = "0055_scim_external_id"
branch_labels = None
depends_on = None


APPROVALS = "approvals"
DELEGATIONS = "approval_delegations"

APPROVAL_INDEXES = (
    ("ix_approvals_tenant_id", (APPROVALS, ("tenant_id",))),
    ("ix_approvals_subject_type", (APPROVALS, ("subject_type",))),
    ("ix_approvals_subject_id", (APPROVALS, ("subject_id",))),
)

DELEGATION_INDEXES = (
    ("ix_approval_delegations_tenant_id", (DELEGATIONS, ("tenant_id",))),
    ("ix_approval_delegations_delegator_id", (DELEGATIONS, ("delegator_id",))),
    ("ix_approval_delegations_delegate_id", (DELEGATIONS, ("delegate_id",))),
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    return {
        col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)
    }


def upgrade() -> None:
    existing = _tables()

    if APPROVALS not in existing:
        op.create_table(
            APPROVALS,
            sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
            sa.Column("tenant_id", sa.String(60), nullable=True),
            sa.Column("subject_type", sa.String(20), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("acted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("approver_id", sa.Integer(), nullable=True),
            sa.Column("requester_id", sa.Integer(), nullable=True),
            sa.Column("delegation_id", sa.Integer(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        print(f"[0056_approval_queue] created {APPROVALS}")
    else:
        print(f"[0056_approval_queue] {APPROVALS} already present; skipping")

    if DELEGATIONS not in existing:
        op.create_table(
            DELEGATIONS,
            sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
            sa.Column("tenant_id", sa.String(60), nullable=True),
            sa.Column("delegator_id", sa.Integer(), nullable=False),
            sa.Column("delegate_id", sa.Integer(), nullable=False),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("scope_note", sa.Text(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        print(f"[0056_approval_queue] created {DELEGATIONS}")
    else:
        print(f"[0056_approval_queue] {DELEGATIONS} already present; skipping")

    for name, (table, columns) in APPROVAL_INDEXES + DELEGATION_INDEXES:
        if create_index_if_missing(name, table, list(columns)):
            print(f"[0056_approval_queue] created index {name}")
        else:
            print(f"[0056_approval_queue] index {name} already present; skipping")

    # Nullable FK links: pre-queue rows backfill rather than break.
    if "leave_requests" in existing and "approval_id" not in _columns("leave_requests"):
        op.add_column("leave_requests", sa.Column("approval_id", sa.Integer(), nullable=True))
        print("[0056_approval_queue] added leave_requests.approval_id")
    if "timesheets" in existing and "approval_id" not in _columns("timesheets"):
        op.add_column("timesheets", sa.Column("approval_id", sa.Integer(), nullable=True))
        print("[0056_approval_queue] added timesheets.approval_id")
    if "time_correction_requests" in existing:
        cols = _columns("time_correction_requests")
        if "decision_note" not in cols:
            op.add_column("time_correction_requests", sa.Column("decision_note", sa.Text(), nullable=True))
            print("[0056_approval_queue] added time_correction_requests.decision_note")
        if "original_clock_in" not in cols:
            op.add_column(
                "time_correction_requests",
                sa.Column("original_clock_in", sa.DateTime(timezone=True), nullable=True),
            )
            print("[0056_approval_queue] added time_correction_requests.original_clock_in")
        if "original_clock_out" not in cols:
            op.add_column(
                "time_correction_requests",
                sa.Column("original_clock_out", sa.DateTime(timezone=True), nullable=True),
            )
            print("[0056_approval_queue] added time_correction_requests.original_clock_out")

    _backfill()


def _backfill() -> None:
    """Mirror pre-queue decisions into shared rows (idempotent).

    Pending/submitted rows get pending approvals; decided rows get decided
    approvals mirroring decided_at/decided_by. Rows that already carry an
    approval link are skipped, so a re-run changes nothing.
    """
    bind = op.get_bind()

    if "leave_requests" in _tables():
        rows = bind.execute(
            sa.text(
                "SELECT id, tenant_id, status, decided_by, decided_at "
                "FROM leave_requests WHERE approval_id IS NULL"
            )
        ).fetchall()
        for req_id, tenant_id, status, decided_by, decided_at in rows:
            if status == "Pending":
                st, note, acted, approver = "pending", None, None, None
            elif status == "Approved":
                st, note = "approved", "backfilled: approved before the shared queue"
                acted, approver = decided_at, decided_by
            elif status == "Rejected":
                st, note = "rejected", "backfilled: rejected before the shared queue"
                acted, approver = decided_at, decided_by
            else:
                continue
            approval_id = bind.execute(
                sa.text(
                    "INSERT INTO approvals (tenant_id, subject_type, subject_id, "
                    "status, note, acted_at, approver_id) "
                    "VALUES (:t, 'leave_request', :s, :st, :n, :a, :ap) "
                    "RETURNING id"
                ),
                {"t": tenant_id, "s": req_id, "st": st, "n": note,
                 "a": acted, "ap": approver},
            ).scalar()
            bind.execute(
                sa.text("UPDATE leave_requests SET approval_id = :a WHERE id = :i"),
                {"a": approval_id, "i": req_id},
            )
        print(f"[0056_approval_queue] backfilled {len(rows)} leave requests")

    if "timesheets" in _tables():
        rows = bind.execute(
            sa.text(
                "SELECT id, tenant_id, status, approved_by, approved_at "
                "FROM timesheets WHERE approval_id IS NULL AND status IN ('Submitted', 'Approved')"
            )
        ).fetchall()
        for sheet_id, tenant_id, status, approved_by, approved_at in rows:
            if status == "Submitted":
                st, note, acted, approver = "pending", None, None, None
            else:
                st = "approved"
                note = "backfilled: approved before the shared queue"
                acted, approver = approved_at, approved_by
            approval_id = bind.execute(
                sa.text(
                    "INSERT INTO approvals (tenant_id, subject_type, subject_id, "
                    "status, note, acted_at, approver_id) "
                    "VALUES (:t, 'timesheet', :s, :st, :n, :a, :ap) "
                    "RETURNING id"
                ),
                {"t": tenant_id, "s": sheet_id, "st": st, "n": note,
                 "a": acted, "ap": approver},
            ).scalar()
            bind.execute(
                sa.text("UPDATE timesheets SET approval_id = :a WHERE id = :i"),
                {"a": approval_id, "i": sheet_id},
            )
        print(f"[0056_approval_queue] backfilled {len(rows)} timesheets")


def downgrade() -> None:
    bind = op.get_bind()
    existing = _tables()

    # Indexes the baseline may have built from live model metadata
    # (``index=True``) must go before their columns.
    for name, table in (
        ("ix_leave_requests_approval_id", "leave_requests"),
        ("ix_timesheets_approval_id", "timesheets"),
    ):
        if drop_index_if_present(name, table):
            print(f"[0056_approval_queue] dropped index {name}")

    for table, column in (
        ("leave_requests", "approval_id"),
        ("timesheets", "approval_id"),
        ("time_correction_requests", "decision_note"),
        ("time_correction_requests", "original_clock_in"),
        ("time_correction_requests", "original_clock_out"),
    ):
        if table in existing and column in _columns(table):
            op.drop_column(table, column)
            print(f"[0056_approval_queue] dropped {table}.{column}")

    for name, (table, _cols) in DELEGATION_INDEXES + APPROVAL_INDEXES:
        if drop_index_if_present(name, table):
            print(f"[0056_approval_queue] dropped index {name}")

    for table in (DELEGATIONS, APPROVALS):
        if table in _tables():
            op.drop_table(table)
            print(f"[0056_approval_queue] dropped {table}")
