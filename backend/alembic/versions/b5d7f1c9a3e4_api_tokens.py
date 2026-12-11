"""api_tokens: read-only keys for another application on this machine (REA Spacio model bridge)

Revision ID: b5d7f1c9a3e4
Revises: f3c8a5e1b9d2
Create Date: 2026-11-16 10:00:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b5d7f1c9a3e4'
down_revision: Union[str, Sequence[str], None] = 'f3c8a5e1b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('api_tokens'):
        return
    op.create_table(
        'api_tokens',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('token_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('label', sa.String(200), nullable=False),
        sa.Column('scope', sa.String(50), nullable=False),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=True),
        sa.Column('created_by', sa.String(100), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
        sa.Column('last_used_at', sa.DateTime(), nullable=True),
        sa.Column('use_count', sa.Integer(), nullable=False),
        sa.Column('revoked_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_api_tokens_token_hash', 'api_tokens', ['token_hash'], unique=True)
    op.create_index('ix_api_tokens_project_id', 'api_tokens', ['project_id'])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('api_tokens'):
        op.drop_index('ix_api_tokens_project_id', table_name='api_tokens')
        op.drop_index('ix_api_tokens_token_hash', table_name='api_tokens')
        op.drop_table('api_tokens')
