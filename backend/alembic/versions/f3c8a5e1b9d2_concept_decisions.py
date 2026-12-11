"""concept_decisions: Decision Room records (which concept version was approved, by whom, when and why)

Revision ID: f3c8a5e1b9d2
Revises: e7b2c9d4a1f3
Create Date: 2026-11-09 12:30:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f3c8a5e1b9d2'
down_revision: Union[str, Sequence[str], None] = 'e7b2c9d4a1f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('concept_decisions'):
        return
    op.create_table(
        'concept_decisions',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('option_ids_json', sa.Text(), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('created_by', sa.String(100), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('chosen_concept_id', sa.Integer(), nullable=True),
        sa.Column('chosen_label', sa.String(300), nullable=False),
        sa.Column('decided_by', sa.String(100), nullable=False),
        sa.Column('decided_at', sa.DateTime(), nullable=True),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('snapshot_json', sa.Text(), nullable=False),
    )
    op.create_index('ix_concept_decisions_project_id', 'concept_decisions', ['project_id'])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('concept_decisions'):
        op.drop_index('ix_concept_decisions_project_id', table_name='concept_decisions')
        op.drop_table('concept_decisions')
