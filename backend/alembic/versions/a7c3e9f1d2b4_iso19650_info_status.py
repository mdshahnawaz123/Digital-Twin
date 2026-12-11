"""ISO 19650 information status: code and revision on models and handover documents, and the change history

Revision ID: a7c3e9f1d2b4
Revises: 950a4babe62e
Create Date: 2026-12-08 11:30:00.000000

Idempotent: start-up create_all / the SQLite column check may already have added them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7c3e9f1d2b4'
down_revision: Union[str, Sequence[str], None] = '950a4babe62e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLS = (("info_status", sa.String(10)), ("info_revision", sa.String(20)))


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for table in ("model_files", "handover_documents"):
        have = {c["name"] for c in insp.get_columns(table)}
        missing = [(n, t) for n, t in COLS if n not in have]
        if missing:
            with op.batch_alter_table(table) as b:
                for n, t in missing:
                    b.add_column(sa.Column(n, t, nullable=True))
    if not insp.has_table("info_status_history"):
        op.create_table(
            "info_status_history",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("object_id", sa.Integer(), nullable=False),
            sa.Column("from_code", sa.String(10), nullable=True),
            sa.Column("to_code", sa.String(10), nullable=True),
            sa.Column("from_revision", sa.String(20), nullable=True),
            sa.Column("to_revision", sa.String(20), nullable=True),
            sa.Column("changed_by", sa.String(100), nullable=False),
            sa.Column("note", sa.Text(), nullable=False),
            sa.Column("changed_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_info_status_history_project_id", "info_status_history", ["project_id"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("info_status_history"):
        op.drop_index("ix_info_status_history_project_id", table_name="info_status_history")
        op.drop_table("info_status_history")
    for table in ("model_files", "handover_documents"):
        have = {c["name"] for c in insp.get_columns(table)}
        with op.batch_alter_table(table) as b:
            for n, _t in COLS:
                if n in have:
                    b.drop_column(n)
