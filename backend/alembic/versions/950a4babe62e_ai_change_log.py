"""ai_change_log: state changes made by AI keys with reversible undo history

Revision ID: 950a4babe62e
Revises: b5d7f1c9a3e4
Create Date: 2026-11-17 15:10:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '950a4babe62e'
down_revision: Union[str, Sequence[str], None] = 'b5d7f1c9a3e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('ai_change_log'):
        return
    op.create_table(
        'ai_change_log',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('token_id', sa.Integer(), sa.ForeignKey('api_tokens.id', ondelete='SET NULL'), nullable=True),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('kind', sa.String(50), nullable=False),
        sa.Column('object_id', sa.String(100), nullable=False),
        sa.Column('before_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('after_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('undone_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_ai_change_log_project_id', 'ai_change_log', ['project_id'])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('ai_change_log'):
        op.drop_index('ix_ai_change_log_project_id', table_name='ai_change_log')
        op.drop_table('ai_change_log')
