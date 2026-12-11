"""concept_versions placement on the site (place_x, place_y, place_rot_deg, placement_source, placement_note)

Revision ID: e7b2c9d4a1f3
Revises: d9a4b6c3e2f1
Create Date: 2026-11-09 11:30:00.000000

Idempotent: start-up create_all / the SQLite patch may already have added them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7b2c9d4a1f3'
down_revision: Union[str, Sequence[str], None] = 'd9a4b6c3e2f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLS = (
    ('place_x', sa.Float(), sa.text('0')),
    ('place_y', sa.Float(), sa.text('0')),
    ('place_rot_deg', sa.Float(), sa.text('0')),
    ('placement_source', sa.String(10), sa.text("'none'")),
    ('placement_note', sa.Text(), sa.text("''")),
)


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('concept_versions'):
        return
    have = {c['name'] for c in insp.get_columns('concept_versions')}
    missing = [c for c in COLS if c[0] not in have]
    if missing:
        with op.batch_alter_table('concept_versions') as b:
            for name, typ, default in missing:
                b.add_column(sa.Column(name, typ, nullable=False, server_default=default))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('concept_versions'):
        return
    have = {c['name'] for c in insp.get_columns('concept_versions')}
    with op.batch_alter_table('concept_versions') as b:
        for name, _t, _d in COLS:
            if name in have:
                b.drop_column(name)
