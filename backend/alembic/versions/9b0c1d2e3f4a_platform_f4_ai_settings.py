"""platform_f4_ai_settings (organisations.ai_enabled, organisations.ai_monthly_token_budget, projects.ai_enabled)

Revision ID: 9b0c1d2e3f4a
Revises: 8a9b0c1d2e3f
Create Date: 2026-11-04 19:45:00.000000

Idempotent: start-up create_all / the SQLite patch may already have added the columns.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '9b0c1d2e3f4a'
down_revision: Union[str, Sequence[str], None] = '8a9b0c1d2e3f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (('organisations', 'ai_enabled', sa.Boolean()),
           ('organisations', 'ai_monthly_token_budget', sa.Integer()),
           ('projects', 'ai_enabled', sa.Boolean()))


def _has(table: str, col: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return insp.has_table(table) and any(c['name'] == col for c in insp.get_columns(table))


def upgrade() -> None:
    for table, col, typ in COLUMNS:
        if sa.inspect(op.get_bind()).has_table(table) and not _has(table, col):
            with op.batch_alter_table(table) as b:
                b.add_column(sa.Column(col, typ, nullable=True))


def downgrade() -> None:
    for table, col, _ in reversed(COLUMNS):
        if _has(table, col):
            with op.batch_alter_table(table) as b:
                b.drop_column(col)
