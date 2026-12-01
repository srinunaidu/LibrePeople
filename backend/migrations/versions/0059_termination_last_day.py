"""termination last-day record (wave7 offboarding lane, criterion 3)

Revision ID: 0059_termination_last_day
Revises: 0058_onboarding_task_completion
Create Date: 2026-11-30

What this changes
-----------------
* ``terminations.separated_by`` — nullable FK to ``users.id``: the account
  that recorded the employee's last day.
* ``terminations.separated_at`` — nullable timestamptz: when the
  separation was recorded (UTC, written by the application).

The last-day action is the only path that flips an employee to a
separated (inactive) state; generic termination create/update never touch
the employee row. No backfill: history cannot invent an actor it never
recorded — rows completed before this action carry NULLs.

Expand-only
-----------
Two nullable columns, no rows touched. The downgrade drops both columns.
Idempotent: each ``add_column`` runs only when the column is absent
(fresh ``create_all()`` databases already emit them from the model).
The migration imports no model.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0059_termination_last_day"
down_revision = "0058_onboarding_task_completion"
branch_labels = None
depends_on = None

TABLE = "terminations"


def _existing(bind) -> set[str]:
    return {col["name"] for col in sa.inspect(bind).get_columns(TABLE)}


def _add(bind, column: sa.Column) -> None:
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            batch.add_column(column)
    else:
        op.add_column(TABLE, column)
    print(f"[0059_termination_last_day] added {TABLE}.{column.name}")


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        print(f"[0059_termination_last_day] {TABLE} absent; skipping")
        return
    existing = _existing(bind)
    if "separated_by" not in existing:
        _add(
            bind,
            sa.Column(
                "separated_by",
                sa.Integer(),
                # Named: SQLite batch mode re-emits table-level constraints
                # and Alembic requires a name for them.
                sa.ForeignKey(
                    "users.id", name="fk_terminations_separated_by_users"
                ),
                nullable=True,
            ),
        )
    else:
        print(f"[0059_termination_last_day] {TABLE}.separated_by already present; skipping")
    if "separated_at" not in existing:
        _add(bind, sa.Column("separated_at", sa.DateTime(timezone=True), nullable=True))
    else:
        print(f"[0059_termination_last_day] {TABLE}.separated_at already present; skipping")


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        return
    existing = _existing(bind)
    for name in ("separated_at", "separated_by"):
        if name not in existing:
            continue
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_column(name)
        else:
            op.drop_column(TABLE, name)
        print(f"[0059_termination_last_day] dropped {TABLE}.{name}")
