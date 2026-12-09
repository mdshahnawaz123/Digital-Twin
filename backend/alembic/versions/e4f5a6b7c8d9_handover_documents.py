"""handover_documents (documents on elements and units)

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-11-05 15:00:00.000000

Idempotent: start-up create_all may already have created them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e4f5a6b7c8d9'
down_revision: Union[str, Sequence[str], None] = 'd3e4f5a6b7c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('handover_documents'):
        op.create_table(
            'handover_documents',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('doc_type', sa.String(length=30), nullable=False),
            sa.Column('filename', sa.String(length=255), nullable=False),
            sa.Column('content_type', sa.String(length=100), nullable=False),
            sa.Column('size', sa.Integer(), nullable=False),
            sa.Column('sha256', sa.String(length=64), nullable=False),
            sa.Column('storage_key', sa.String(length=500), nullable=False),
            sa.Column('uploaded_by', sa.String(length=100), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_handover_documents_project_id', 'handover_documents', ['project_id'])
    if not insp.has_table('handover_links'):
        op.create_table(
            'handover_links',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('document_id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('kind', sa.String(length=10), nullable=False),
            sa.Column('model_id', sa.Integer(), nullable=True),
            sa.Column('global_id', sa.String(length=50), nullable=True),
            sa.Column('unit_key', sa.String(length=100), nullable=True),
            sa.Column('label', sa.String(length=255), nullable=False),
            sa.ForeignKeyConstraint(['document_id'], ['handover_documents.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        for col in ('document_id', 'project_id', 'global_id', 'unit_key'):
            op.create_index(f'ix_handover_links_{col}', 'handover_links', [col])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for t in ('handover_links', 'handover_documents'):
        if insp.has_table(t):
            op.drop_table(t)
