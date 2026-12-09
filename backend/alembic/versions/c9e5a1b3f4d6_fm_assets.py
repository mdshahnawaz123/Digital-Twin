"""fm_assets and fm_service_log: facility management asset records and service visits

Revision ID: c9e5a1b3f4d6
Revises: b8d4f0a2e3c5
Create Date: 2026-12-08 13:00:00.000000

Idempotent: start-up create_all may already have created them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c9e5a1b3f4d6'
down_revision: Union[str, Sequence[str], None] = 'b8d4f0a2e3c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('fm_assets'):
        op.create_table(
            'fm_assets',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
            sa.Column('global_id', sa.String(50), nullable=False),
            sa.Column('asset_tag', sa.String(100), nullable=True),
            sa.Column('serial_number', sa.String(100), nullable=True),
            sa.Column('installation_date', sa.Date(), nullable=True),
            sa.Column('warranty_start', sa.Date(), nullable=True),
            sa.Column('warranty_end', sa.Date(), nullable=True),
            sa.Column('service_interval_months', sa.Integer(), nullable=True),
            sa.Column('last_service_date', sa.Date(), nullable=True),
            sa.Column('condition', sa.String(20), nullable=True),
            sa.Column('notes', sa.Text(), nullable=False),
            sa.Column('updated_by', sa.String(100), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.UniqueConstraint('project_id', 'global_id', name='uq_fm_asset_project_guid'),
        )
        op.create_index('ix_fm_assets_project_id', 'fm_assets', ['project_id'])
        op.create_index('ix_fm_assets_global_id', 'fm_assets', ['global_id'])
    if not insp.has_table('fm_service_log'):
        op.create_table(
            'fm_service_log',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
            sa.Column('asset_id', sa.Integer(), sa.ForeignKey('fm_assets.id', ondelete='CASCADE'), nullable=False),
            sa.Column('service_date', sa.Date(), nullable=False),
            sa.Column('kind', sa.String(20), nullable=False),
            sa.Column('note', sa.Text(), nullable=False),
            sa.Column('done_by', sa.String(100), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
        )
        op.create_index('ix_fm_service_log_project_id', 'fm_service_log', ['project_id'])
        op.create_index('ix_fm_service_log_asset_id', 'fm_service_log', ['asset_id'])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table('fm_service_log'):
        op.drop_index('ix_fm_service_log_asset_id', table_name='fm_service_log')
        op.drop_index('ix_fm_service_log_project_id', table_name='fm_service_log')
        op.drop_table('fm_service_log')
    if insp.has_table('fm_assets'):
        op.drop_index('ix_fm_assets_global_id', table_name='fm_assets')
        op.drop_index('ix_fm_assets_project_id', table_name='fm_assets')
        op.drop_table('fm_assets')
