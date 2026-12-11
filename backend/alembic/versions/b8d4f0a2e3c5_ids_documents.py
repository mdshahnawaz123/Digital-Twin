"""ids_documents: IDS files (buildingSMART Information Delivery Specification) uploaded to a project

Revision ID: b8d4f0a2e3c5
Revises: a7c3e9f1d2b4
Create Date: 2026-12-08 12:10:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b8d4f0a2e3c5'
down_revision: Union[str, Sequence[str], None] = 'a7c3e9f1d2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('ids_documents'):
        return
    op.create_table(
        'ids_documents',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('filename', sa.String(255), nullable=False),
        sa.Column('xml', sa.Text(), nullable=False),
        sa.Column('specification_count', sa.Integer(), nullable=False),
        sa.Column('uploaded_by', sa.String(100), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_ids_documents_project_id', 'ids_documents', ['project_id'])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('ids_documents'):
        op.drop_index('ix_ids_documents_project_id', table_name='ids_documents')
        op.drop_table('ids_documents')
