"""platform_baseline_catch_up: tables, columns and indexes that only start-up create_all / the SQLite patch made

Revision ID: a0b1c2d3e4f5
Revises: 9b0c1d2e3f4a
Create Date: 2026-11-04 20:10:00.000000

Until now `alembic upgrade head` on an empty database did not give a complete schema: these tables were only made by
start-up `create_all` (users, sessions, field_visibility_rules, viewpoints, issues, issue_comments,
model_check_results), these columns only by the SQLite start-up patch (model_files.version / parent_model_id /
is_latest, projects.is_confidential), and some indexes were never migrated. Found with Alembic autogenerate on
PostgreSQL. A hosted platform must be buildable by Alembic alone.

Everything here is created only if missing, and nothing is dropped, so it is safe on every existing install.
The 7 tables are created from the model definitions of this release (a catch-up baseline). Later changes to
them get their own migrations.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a0b1c2d3e4f5'
down_revision: Union[str, Sequence[str], None] = '9b0c1d2e3f4a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('users', 'sessions', 'field_visibility_rules', 'viewpoints', 'issues', 'issue_comments', 'model_check_results')
INDEXED = ('elements', 'live_value', 'model_files', 'property', 'units') + TABLES


def _insp():
    return sa.inspect(op.get_bind())


def _cols(table):
    return {c['name'] for c in _insp().get_columns(table)}


def upgrade() -> None:
    from app.models import Base

    bind = op.get_bind()
    md = Base.metadata
    # 1. tables (in dependency order: the metadata sorts them)
    for t in md.sorted_tables:
        if t.name in TABLES and not _insp().has_table(t.name):
            t.create(bind)
    # 2. columns the SQLite start-up patch adds on old installs
    if 'version' not in _cols('model_files'):
        with op.batch_alter_table('model_files') as b:
            b.add_column(sa.Column('version', sa.Integer(), server_default='1', nullable=False))
    if 'parent_model_id' not in _cols('model_files'):
        with op.batch_alter_table('model_files') as b:
            b.add_column(sa.Column('parent_model_id', sa.Integer(), nullable=True))
            b.create_foreign_key('fk_model_files_parent_model_id', 'model_files', ['parent_model_id'], ['id'], ondelete='SET NULL')
    if 'is_latest' not in _cols('model_files'):
        with op.batch_alter_table('model_files') as b:
            b.add_column(sa.Column('is_latest', sa.Boolean(), server_default=sa.true(), nullable=False))
    if 'is_confidential' not in _cols('projects'):
        with op.batch_alter_table('projects') as b:
            b.add_column(sa.Column('is_confidential', sa.Boolean(), server_default=sa.false(), nullable=False))
    # 3. indexes declared on the models but missing in the database
    for name in INDEXED:
        if not _insp().has_table(name):
            continue
        have = {i['name'] for i in _insp().get_indexes(name)}
        for ix in md.tables[name].indexes:
            if ix.name not in have:
                ix.create(bind)


def downgrade() -> None:
    # A catch-up baseline: these objects belong to the schema itself (older installs had them from start-up), so
    # nothing is removed on downgrade.
    pass
