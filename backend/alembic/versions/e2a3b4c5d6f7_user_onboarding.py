"""user_onboarding: server-side demo project seeding and first-run guide state (T-022)

Revision ID: e2a3b4c5d6f7
Revises: d1f2a3b4c5e6
Create Date: 2026-12-10 17:10:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e2a3b4c5d6f7"
down_revision: Union[str, Sequence[str], None] = "d1f2a3b4c5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("user_onboarding"):
        op.create_table(
            "user_onboarding",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("demo_project_id", sa.Integer(), nullable=True),
            sa.Column("demo_seeded", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("guide_dismissed", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("guide_step", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_user_onboarding_user_id", "user_onboarding", ["user_id"], unique=True)


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("user_onboarding"):
        try:
            op.drop_index("ix_user_onboarding_user_id", table_name="user_onboarding")
        except Exception:
            pass
        op.drop_table("user_onboarding")
