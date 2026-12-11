"""platform_job_lease (jobs.locked_by, jobs.heartbeat_at)

Revision ID: b1c2d3e4f5a6
Revises: a0b1c2d3e4f5
Create Date: 2026-11-04 21:50:00.000000

Idempotent: start-up create_all / the SQLite patch may already have added them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b1c2d3e4f5a6'
down_revision: Union[str, Sequence[str], None] = 'a0b1c2d3e4f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols():
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns('jobs')}


def _idx():
    return {i['name'] for i in sa.inspect(op.get_bind()).get_indexes('jobs')}


def upgrade() -> None:
    if 'locked_by' not in _cols():
        with op.batch_alter_table('jobs') as b:
            b.add_column(sa.Column('locked_by', sa.String(length=100), nullable=True))
    if 'heartbeat_at' not in _cols():
        with op.batch_alter_table('jobs') as b:
            b.add_column(sa.Column('heartbeat_at', sa.DateTime(), nullable=True))
    if 'ix_jobs_heartbeat_at' not in _idx():
        op.create_index('ix_jobs_heartbeat_at', 'jobs', ['heartbeat_at'])


def downgrade() -> None:
    if 'ix_jobs_heartbeat_at' in _idx():
        op.drop_index('ix_jobs_heartbeat_at', table_name='jobs')
    for col in ('heartbeat_at', 'locked_by'):
        if col in _cols():
            with op.batch_alter_table('jobs') as b:
                b.drop_column(col)
