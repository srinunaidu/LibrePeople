"""onboarding concrete completion (wave7 hire lane, criterion 2)

Revision ID: 0058_onboarding_task_completion
Revises: 0057_company_setup_fields
Create Date: 2026-11-30

What this changes
-----------------
* ``onboarding_tasks.is_completed`` — NOT NULL boolean, server default
  false: the concrete completion flag. The ``status`` string stays for
  history, but completion is this boolean.
* ``onboarding_tasks.completed_by`` — nullable ``VARCHAR(100)``: the
  account that marked the task Completed.
* ``onboarding_tasks.completed_at`` — nullable timestamptz: when it
  happened (UTC, written by the application).

Backfill: rows already carrying ``status='Completed'`` get
``is_completed`` set; their actor/time stay NULL — history cannot invent
an actor it never recorded.

Expand-only
-----------
Three columns, one backfill of the boolean from the status string, no
column changed or dropped. The downgrade drops the three columns.
Idempotent: each ``add_column`` runs only when the column is absent
(fresh ``create_all()`` databases already emit them from the model).
The migration imports no model.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0058_onboarding_task_completion"
down_revision = "0057_company_setup_fields"
branch_labels = None
depends_on = None

TABLE = "onboarding_tasks"


def _existing(bind) -> set[str]:
    return {col["name"] for col in sa.inspect(bind).get_columns(TABLE)}


def _add(bind, column: sa.Column) -> None:
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            batch.add_column(column)
    else:
        op.add_column(TABLE, column)
    print(f"[0058_onboarding_task_completion] added {TABLE}.{column.name}")


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        print(f"[0058_onboarding_task_completion] {TABLE} absent; skipping")
        return
    existing = _existing(bind)
    if "is_completed" not in existing:
        _add(
            bind,
            sa.Column(
                "is_completed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("0"),
            ),
        )
    else:
        print(f"[0058_onboarding_task_completion] {TABLE}.is_completed already present; skipping")
    if "completed_by" not in existing:
        _add(bind, sa.Column("completed_by", sa.String(100), nullable=True))
    else:
        print(f"[0058_onboarding_task_completion] {TABLE}.completed_by already present; skipping")
    if "completed_at" not in existing:
        _add(bind, sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    else:
        print(f"[0058_onboarding_task_completion] {TABLE}.completed_at already present; skipping")
    # Backfill the boolean from the status string. Rows already Completed
    # become completed; their actor/time stay NULL (unknown, not invented).
    bind.execute(
        sa.text(
            "UPDATE onboarding_tasks SET is_completed = 1 WHERE status = 'Completed'"
        )
    )
    print(f"[0058_onboarding_task_completion] backfilled {TABLE}.is_completed from status")


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        return
    existing = _existing(bind)
    for name in ("completed_at", "completed_by", "is_completed"):
        if name not in existing:
            continue
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_column(name)
        else:
            op.drop_column(TABLE, name)
        print(f"[0058_onboarding_task_completion] dropped {TABLE}.{name}")
