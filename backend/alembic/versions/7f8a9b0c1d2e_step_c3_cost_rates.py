"""step_c3_cost_rates (5D cost)

Revision ID: 7f8a9b0c1d2e
Revises: 6e7f8a9b0c1d
Create Date: 2026-11-04 15:00:00.000000

The table may already exist (start-up create_all): created only if missing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '7f8a9b0c1d2e'
down_revision: Union[str, Sequence[str], None] = '6e7f8a9b0c1d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table('cost_rates'):
        op.create_table(
            'cost_rates',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('seq', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('code', sa.String(length=100), nullable=False),
            sa.Column('description', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('category', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('type_filter', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('building', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('level', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('measure', sa.String(length=20), nullable=False),
            sa.Column('rate', sa.Float(), nullable=False),
            sa.Column('currency', sa.String(length=10), nullable=False, server_default='AED'),
            sa.Column('imported_at', sa.DateTime(), nullable=False, server_default=sa.text('(CURRENT_TIMESTAMP)')),
            sa.Column('imported_by', sa.String(length=100), nullable=False, server_default='admin'),
            sa.Column('filename', sa.String(length=255), nullable=False, server_default=''),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('project_id', 'code', name='uq_cost_rate_code'),
        )
        with op.batch_alter_table('cost_rates', schema=None) as b:
            b.create_index('ix_cost_rates_project_id', ['project_id'], unique=False)


def downgrade() -> None:
    if _has_table('cost_rates'):
        op.drop_table('cost_rates')
