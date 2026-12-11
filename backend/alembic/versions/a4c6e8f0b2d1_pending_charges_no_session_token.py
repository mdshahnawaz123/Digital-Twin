"""T-037: stop storing user session tokens in pending_credit_charges.

Deferred and retried charges are now settled by REA account id (taken from `username`, 'rea:<id>') with the
service key, so the session_token column is dropped. Rows written before this migration need nothing from it.

Revision ID: a4c6e8f0b2d1
Revises: f3b4c5d6e7a8
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4c6e8f0b2d1"
down_revision: Union[str, None] = "f3b4c5d6e7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "pending_credit_charges"


def _columns() -> set[str]:
    insp = sa.inspect(op.get_bind())
    if TABLE not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    if "session_token" in _columns():
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column("session_token")


def downgrade() -> None:
    cols = _columns()
    if cols and "session_token" not in cols:
        with op.batch_alter_table(TABLE) as batch:
            batch.add_column(sa.Column("session_token", sa.String(256), nullable=True))
