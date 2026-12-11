"""step_m1_kpi_snapshots

Revision ID: 4c5d6e7f8a9b
Revises: 3b4c5d6e7f8a
Create Date: 2026-11-03 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4c5d6e7f8a9b'
down_revision: Union[str, Sequence[str], None] = '3b4c5d6e7f8a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table('kpi_snapshots'):
        _create_kpi_snapshots()


def _create_kpi_snapshots() -> None:
    op.create_table(
        'kpi_snapshots',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('taken_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('taken_by', sa.String(length=100), server_default='system', nullable=False),
        sa.Column('reason', sa.String(length=50), nullable=False),
        sa.Column('kpi_json', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('kpi_snapshots', schema=None) as batch_op:
        batch_op.create_index('ix_kpi_snapshots_project_id', ['project_id'], unique=False)
        batch_op.create_index('ix_kpi_snapshots_taken_at', ['taken_at'], unique=False)
        batch_op.create_index('ix_kpi_snapshots_reason', ['reason'], unique=False)
        batch_op.create_index('ix_kpi_snapshot_project_time', ['project_id', 'taken_at'], unique=False)


def downgrade() -> None:
    if _has_table('kpi_snapshots'):
        with op.batch_alter_table('kpi_snapshots', schema=None) as batch_op:
            batch_op.drop_index('ix_kpi_snapshot_project_time')
            batch_op.drop_index('ix_kpi_snapshots_reason')
            batch_op.drop_index('ix_kpi_snapshots_taken_at')
            batch_op.drop_index('ix_kpi_snapshots_project_id')
        op.drop_table('kpi_snapshots')
