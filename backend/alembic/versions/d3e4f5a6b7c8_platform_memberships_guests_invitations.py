"""platform_memberships_guests_invitations (F2 step 2)

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-11-05 09:30:00.000000

Memberships (extra firms per person), project guests, one-time invitations (hashed tokens) and the firm a sign-in
works in (sessions.active_org_id). Idempotent: start-up create_all may already have created them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd3e4f5a6b7c8'
down_revision: Union[str, Sequence[str], None] = 'c2d3e4f5a6b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('memberships'):
        op.create_table(
            'memberships',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['org_id'], ['organisations.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('user_id', 'org_id', name='uq_membership_user_org'),
        )
        op.create_index('ix_memberships_user_id', 'memberships', ['user_id'])
        op.create_index('ix_memberships_org_id', 'memberships', ['org_id'])
    if not insp.has_table('project_guests'):
        op.create_table(
            'project_guests',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=False),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('expires_at', sa.DateTime(), nullable=True),
            sa.Column('invited_by', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('project_id', 'user_id', name='uq_guest_project_user'),
        )
        op.create_index('ix_project_guests_project_id', 'project_guests', ['project_id'])
        op.create_index('ix_project_guests_user_id', 'project_guests', ['user_id'])
    if not insp.has_table('invitations'):
        op.create_table(
            'invitations',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('token_hash', sa.String(length=64), nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('kind', sa.String(length=10), nullable=False),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=True),
            sa.Column('guest_days', sa.Integer(), nullable=True),
            sa.Column('note', sa.String(length=200), nullable=False),
            sa.Column('expires_at', sa.DateTime(), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('accepted_at', sa.DateTime(), nullable=True),
            sa.Column('accepted_user_id', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organisations.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_invitations_token_hash', 'invitations', ['token_hash'], unique=True)
        op.create_index('ix_invitations_org_id', 'invitations', ['org_id'])
    cols = {c['name'] for c in insp.get_columns('sessions')}
    if 'active_org_id' not in cols:
        with op.batch_alter_table('sessions') as b:
            b.add_column(sa.Column('active_org_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'active_org_id' in {c['name'] for c in insp.get_columns('sessions')}:
        with op.batch_alter_table('sessions') as b:
            b.drop_column('active_org_id')
    for t in ('invitations', 'project_guests', 'memberships'):
        if insp.has_table(t):
            op.drop_table(t)
