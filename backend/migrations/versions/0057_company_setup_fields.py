"""setup/company §5.1: legal_name + display_name on clients.

Revision ID: 0057_company_setup_fields
Revises: 0056_approval_queue
Create Date: 2026-11-30

What this changes
-----------------
* ``clients.legal_name`` — nullable ``VARCHAR(200)``: the registered entity
  name for invoices, filings and the setup wizard's company step.
* ``clients.display_name`` — nullable ``VARCHAR(200)``: what the product
  shows (document title, shell, branding). Falls back to ``name`` at read
  time when unset, so pre-0057 rows need no backfill.

The India-first defaults (timezone ``Asia/Kolkata``, locale ``en-IN``,
currency ``INR``) are Python-side model/schema defaults, not DDL, so no
column change is needed for them; fresh rows get them from the model and
the setup/company endpoints validate them on write.

Expand-only
-----------
Two nullable columns, no rows touched, no values backfilled. The downgrade
drops both columns. Idempotent: each ``add_column`` runs only when the
column is absent (fresh ``create_all()`` databases already emit them from
the model). The migration imports no model.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0057_company_setup_fields"
down_revision = "0056_approval_queue"
branch_labels = None
depends_on = None

TABLE = "clients"
COLUMNS: tuple[tuple[str, int], ...] = (
    ("legal_name", 200),
    ("display_name", 200),
)


def _columns(bind) -> set[str]:
    return {col["name"] for col in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        print(f"[0057_company_setup_fields] {TABLE} absent; skipping")
        return
    existing = _columns(bind)
    for name, length in COLUMNS:
        if name in existing:
            print(f"[0057_company_setup_fields] {TABLE}.{name} already present; skipping")
            continue
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(TABLE) as batch:
                batch.add_column(sa.Column(name, sa.String(length), nullable=True))
        else:
            op.add_column(TABLE, sa.Column(name, sa.String(length), nullable=True))
        print(f"[0057_company_setup_fields] added {TABLE}.{name}")


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        return
    existing = _columns(bind)
    for name, _length in COLUMNS:
        if name not in existing:
            continue
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_column(name)
        else:
            op.drop_column(TABLE, name)
        print(f"[0057_company_setup_fields] dropped {TABLE}.{name}")
