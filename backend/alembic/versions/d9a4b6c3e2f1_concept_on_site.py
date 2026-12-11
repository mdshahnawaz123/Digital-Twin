"""concept_versions.on_site (the concept shown on the site for everyone)

Revision ID: d9a4b6c3e2f1
Revises: c5d8e2f1a7b3
Create Date: 2026-11-05 23:50:00.000000

Idempotent: start-up create_all / the SQLite patch may already have added it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd9a4b6c3e2f1'
down_revision: Union[str, Sequence[str], None] = 'c5d8e2f1a7b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table('concept_versions') and 'on_site' not in {c['name'] for c in insp.get_columns('concept_versions')}:
        with op.batch_alter_table('concept_versions') as b:
            b.add_column(sa.Column('on_site', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table('concept_versions') and 'on_site' in {c['name'] for c in insp.get_columns('concept_versions')}:
        with op.batch_alter_table('concept_versions') as b:
            b.drop_column('on_site')
