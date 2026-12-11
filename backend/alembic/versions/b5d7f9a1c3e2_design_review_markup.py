"""Design review markup fields on issues, comments, and concept decisions (T-034).

Revision ID: b5d7f9a1c3e2
Revises: a4c6e8f0b2d1
Create Date: 2026-12-11
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "b5d7f9a1c3e2"
down_revision: Union[str, None] = "a4c6e8f0b2d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())

    if insp.has_table("issues"):
        issue_cols = {c["name"] for c in insp.get_columns("issues")}
        if "markup_json" not in issue_cols:
            op.add_column("issues", sa.Column("markup_json", sa.Text(), nullable=True))
        if "concept_version_id" not in issue_cols:
            op.add_column("issues", sa.Column("concept_version_id", sa.Integer(), nullable=True))

    if insp.has_table("issue_comments"):
        comment_cols = {c["name"] for c in insp.get_columns("issue_comments")}
        if "markup_json" not in comment_cols:
            op.add_column("issue_comments", sa.Column("markup_json", sa.Text(), nullable=True))
        if "viewpoint_data" not in comment_cols:
            op.add_column("issue_comments", sa.Column("viewpoint_data", sa.Text(), nullable=True))
        if "snapshot_png_base64" not in comment_cols:
            op.add_column("issue_comments", sa.Column("snapshot_png_base64", sa.Text(), nullable=True))

    if insp.has_table("concept_decisions"):
        dec_cols = {c["name"] for c in insp.get_columns("concept_decisions")}
        if "cited_markup_ids_json" not in dec_cols:
            op.add_column(
                "concept_decisions",
                sa.Column("cited_markup_ids_json", sa.Text(), nullable=False, server_default="[]"),
            )


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())

    if insp.has_table("concept_decisions"):
        dec_cols = {c["name"] for c in insp.get_columns("concept_decisions")}
        if "cited_markup_ids_json" in dec_cols:
            with op.batch_alter_table("concept_decisions") as batch_op:
                batch_op.drop_column("cited_markup_ids_json")

    if insp.has_table("issue_comments"):
        comment_cols = {c["name"] for c in insp.get_columns("issue_comments")}
        to_drop = [c for c in ("snapshot_png_base64", "viewpoint_data", "markup_json") if c in comment_cols]
        if to_drop:
            with op.batch_alter_table("issue_comments") as batch_op:
                for col in to_drop:
                    batch_op.drop_column(col)

    if insp.has_table("issues"):
        issue_cols = {c["name"] for c in insp.get_columns("issues")}
        to_drop = [c for c in ("concept_version_id", "markup_json") if c in issue_cols]
        if to_drop:
            with op.batch_alter_table("issues") as batch_op:
                for col in to_drop:
                    batch_op.drop_column(col)
