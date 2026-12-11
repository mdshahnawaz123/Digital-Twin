"""pending_credit_charges: unpaid and deferred credit charges for hosted mode (T-021)

Revision ID: d1f2a3b4c5e6
Revises: c9e5a1b3f4d6
Create Date: 2026-12-10 16:15:00.000000

Idempotent: start-up create_all may already have created it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d1f2a3b4c5e6"
down_revision: Union[str, Sequence[str], None] = "c9e5a1b3f4d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("pending_credit_charges"):
        op.create_table(
            "pending_credit_charges",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("request_id", sa.String(64), nullable=False),
            sa.Column("username", sa.String(120), nullable=False),
            sa.Column("session_token", sa.String(256), nullable=True),
            sa.Column("action", sa.String(120), nullable=False),
            sa.Column("model_id", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("next_retry_at", sa.DateTime(), nullable=False),
            sa.Column("charged_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_pending_credit_charges_request_id", "pending_credit_charges", ["request_id"], unique=True)
        op.create_index("ix_pending_credit_charges_username", "pending_credit_charges", ["username"])
        op.create_index("ix_pending_credit_charges_model_id", "pending_credit_charges", ["model_id"])
        op.create_index("ix_pending_credit_charges_status", "pending_credit_charges", ["status"])
        op.create_index("ix_pending_credit_charges_next_retry_at", "pending_credit_charges", ["next_retry_at"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("pending_credit_charges"):
        for idx in (
            "ix_pending_credit_charges_next_retry_at",
            "ix_pending_credit_charges_status",
            "ix_pending_credit_charges_model_id",
            "ix_pending_credit_charges_username",
            "ix_pending_credit_charges_request_id",
        ):
            try:
                op.drop_index(idx, table_name="pending_credit_charges")
            except Exception:
                pass
        op.drop_table("pending_credit_charges")
