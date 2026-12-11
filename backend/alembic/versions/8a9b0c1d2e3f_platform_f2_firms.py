"""platform_f2_firms (organisations; projects.org_id, users.org_id)

Revision ID: 8a9b0c1d2e3f
Revises: 7f8a9b0c1d2e
Create Date: 2026-11-04 18:30:00.000000

Idempotent like the others: start-up create_all / the SQLite patch may already have added them.
Existing rows are put in the "Default firm" by the app on start-up (app.tenancy.ensure_default_firm).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '8a9b0c1d2e3f'
down_revision: Union[str, Sequence[str], None] = '7f8a9b0c1d2e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _insp():
    return sa.inspect(op.get_bind())


def _has_column(table: str, col: str) -> bool:
    return _insp().has_table(table) and any(c['name'] == col for c in _insp().get_columns(table))


def upgrade() -> None:
    if not _insp().has_table('organisations'):
        op.create_table(
            'organisations',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=200), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('(CURRENT_TIMESTAMP)')),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name'),
        )
    for table in ('projects', 'users'):
        # tables still created by start-up create_all (e.g. users) get org_id from the model itself
        if _insp().has_table(table) and not _has_column(table, 'org_id'):
            with op.batch_alter_table(table) as b:
                b.add_column(sa.Column('org_id', sa.Integer(), nullable=True))
                b.create_index(f'ix_{table}_org_id', ['org_id'])
                b.create_foreign_key(f'fk_{table}_org_id', 'organisations', ['org_id'], ['id'])


def downgrade() -> None:
    insp = _insp()
    for table in ('users', 'projects'):
        if not _has_column(table, 'org_id'):
            continue
        fks = [fk.get('name') for fk in insp.get_foreign_keys(table) if fk.get('constrained_columns') == ['org_id']]
        idx = [i['name'] for i in insp.get_indexes(table) if i.get('column_names') == ['org_id']]
        with op.batch_alter_table(table) as b:
            for name in fks:
                if name:  # databases built by start-up create_all have an unnamed key: dropping the column removes it
                    try:
                        b.drop_constraint(name, type_='foreignkey')
                    except Exception:
                        pass
            for name in idx:
                try:
                    b.drop_index(name)
                except Exception:
                    pass
            b.drop_column('org_id')
    if insp.has_table('organisations'):
        op.drop_table('organisations')
