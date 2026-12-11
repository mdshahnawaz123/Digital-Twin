"""concept_versions (Concept Packages from REA Spacio)

Revision ID: c5d8e2f1a7b3
Revises: b47f8c2e91a5
Create Date: 2026-11-05 23:00:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c5d8e2f1a7b3'
down_revision: Union[str, Sequence[str], None] = 'b47f8c2e91a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('concept_versions'):
        return
    op.create_table(
        'concept_versions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('version_no', sa.Integer(), nullable=False),
        sa.Column('package_id', sa.String(length=64), nullable=False),
        sa.Column('parent_package_id', sa.String(length=64), nullable=True),
        sa.Column('option_name', sa.String(length=255), nullable=False),
        sa.Column('source_project', sa.String(length=255), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('exported_at', sa.String(length=40), nullable=False),
        sa.Column('imported_by', sa.String(length=100), nullable=False),
        sa.Column('imported_at', sa.DateTime(), nullable=False),
        sa.Column('storage_key', sa.String(length=500), nullable=False),
        sa.Column('file_size', sa.Integer(), nullable=False),
        sa.Column('inputs_hash', sa.String(length=64), nullable=False),
        sa.Column('outputs_hash', sa.String(length=64), nullable=False),
        sa.Column('verified', sa.Boolean(), nullable=True),
        sa.Column('verify_note', sa.Text(), nullable=False),
        sa.Column('totals_json', sa.Text(), nullable=False),
        sa.Column('finance_json', sa.Text(), nullable=False),
        sa.Column('unit_count', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'package_id', name='uq_concept_project_package'),
    )
    op.create_index('ix_concept_versions_project_id', 'concept_versions', ['project_id'])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('concept_versions'):
        op.drop_table('concept_versions')
