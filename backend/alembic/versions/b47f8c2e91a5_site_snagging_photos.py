"""site_snagging_photos (T-013: Issue photos for site snagging)

Revision ID: b47f8c2e91a5
Revises: a9c1e5d3b7f2
Create Date: 2026-11-05 16:00:00.000000

Idempotent: start-up create_all may already have created them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b47f8c2e91a5"
down_revision: Union[str, Sequence[str], None] = "a9c1e5d3b7f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("issue_photos"):
        op.create_table(
            "issue_photos",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("issue_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("storage_key", sa.String(length=512), nullable=False),
            sa.Column("content_type", sa.String(length=100), nullable=False),
            sa.Column("width", sa.Integer(), nullable=False),
            sa.Column("height", sa.Integer(), nullable=False),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("thumbnail_key", sa.String(length=512), nullable=False),
            sa.Column("created_by", sa.String(length=100), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_issue_photos_issue_id", "issue_photos", ["issue_id"])
        op.create_index("ix_issue_photos_project_id", "issue_photos", ["project_id"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("issue_photos"):
        op.drop_table("issue_photos")
