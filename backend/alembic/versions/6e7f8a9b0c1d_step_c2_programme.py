"""step_c2_programme (4D construction progress)

Revision ID: 6e7f8a9b0c1d
Revises: 5d6e7f8a9b0c
Create Date: 2026-11-03 22:00:00.000000

Tables may already exist (start-up create_all): each one is created only if missing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '6e7f8a9b0c1d'
down_revision: Union[str, Sequence[str], None] = '5d6e7f8a9b0c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table('programme_activities'):
        op.create_table(
            'programme_activities',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('seq', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('activity_id', sa.String(length=100), nullable=False),
            sa.Column('name', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('building', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('level', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('category', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('global_ids', sa.Text(), nullable=False, server_default='[]'),
            sa.Column('planned_start', sa.Date(), nullable=False),
            sa.Column('planned_finish', sa.Date(), nullable=False),
            sa.Column('actual_start', sa.Date(), nullable=True),
            sa.Column('actual_finish', sa.Date(), nullable=True),
            sa.Column('percent_complete', sa.Float(), nullable=True),
            sa.Column('linked_count', sa.Integer(), nullable=False, server_default='0'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('project_id', 'activity_id', name='uq_programme_activity'),
        )
        with op.batch_alter_table('programme_activities', schema=None) as b:
            b.create_index('ix_programme_activities_project_id', ['project_id'], unique=False)
    if not _has_table('programme_imports'):
        op.create_table(
            'programme_imports',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('imported_at', sa.DateTime(), nullable=False, server_default=sa.text('(CURRENT_TIMESTAMP)')),
            sa.Column('user_name', sa.String(length=100), nullable=False, server_default='admin'),
            sa.Column('filename', sa.String(length=255), nullable=False),
            sa.Column('file_sha256', sa.String(length=64), nullable=False),
            sa.Column('data_date', sa.Date(), nullable=False),
            sa.Column('rows_total', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('rows_valid', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('rows_error', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('status', sa.String(length=50), nullable=False),
            sa.Column('report_json', sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        with op.batch_alter_table('programme_imports', schema=None) as b:
            b.create_index('ix_programme_imports_project_id', ['project_id'], unique=False)
            b.create_index('ix_programme_import_project', ['project_id', 'imported_at'], unique=False)


def downgrade() -> None:
    for t in ('programme_imports', 'programme_activities'):
        if _has_table(t):
            op.drop_table(t)
