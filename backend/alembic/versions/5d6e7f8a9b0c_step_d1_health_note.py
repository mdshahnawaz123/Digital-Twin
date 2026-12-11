"""step_d1_health_note

Revision ID: 5d6e7f8a9b0c
Revises: 4c5d6e7f8a9b
Create Date: 2026-11-03 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5d6e7f8a9b0c'
down_revision: Union[str, Sequence[str], None] = '4c5d6e7f8a9b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _get_columns(table_name: str) -> set:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table(table_name):
        return set()
    return {c['name'] for c in insp.get_columns(table_name)}


def upgrade() -> None:
    cols = _get_columns('model_files')
    if 'health_note' not in cols:
        with op.batch_alter_table('model_files', schema=None) as batch_op:
            batch_op.add_column(sa.Column('health_note', sa.Text(), nullable=True))


def downgrade() -> None:
    cols = _get_columns('model_files')
    if 'health_note' in cols:
        with op.batch_alter_table('model_files', schema=None) as batch_op:
            batch_op.drop_column('health_note')
