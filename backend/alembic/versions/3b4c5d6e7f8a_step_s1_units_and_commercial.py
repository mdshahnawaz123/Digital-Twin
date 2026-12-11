"""step_s1_units_and_commercial

Revision ID: 3b4c5d6e7f8a
Revises: 2a3b4c5d6e7f
Create Date: 2026-11-03 15:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3b4c5d6e7f8a'
down_revision: Union[str, Sequence[str], None] = '2a3b4c5d6e7f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # The app also runs Base.metadata.create_all() at start-up, so on an existing database these tables may already
    # exist (created from the same models). Then there is nothing to create: skip, so `alembic upgrade head` works.
    # 1. Units table
    if not _has_table('units'):
        _create_units()
    if not _has_table('unit_commercial'):
        _create_unit_commercial()
    if not _has_table('commercial_imports'):
        _create_commercial_imports()


def _create_units() -> None:
    op.create_table(
        'units',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('unit_key', sa.String(length=100), nullable=False),
        sa.Column('sort_key', sa.String(length=100), nullable=False),
        sa.Column('building', sa.String(length=100), nullable=False),
        sa.Column('storey', sa.String(length=100), nullable=False),
        sa.Column('unit_type', sa.String(length=100), nullable=False),
        sa.Column('internal_area', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('balcony_area', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('total_area', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('key_source', sa.String(length=50), nullable=False),
        sa.Column('source_note', sa.String(length=255), nullable=True),
        sa.Column('model_id', sa.Integer(), nullable=True),
        sa.Column('member_element_guids', sa.Text(), server_default='[]', nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.ForeignKeyConstraint(['model_id'], ['model_files.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'unit_key', name='uq_unit_project_key'),
    )
    with op.batch_alter_table('units', schema=None) as batch_op:
        batch_op.create_index('ix_units_project_id', ['project_id'], unique=False)
        batch_op.create_index('ix_units_unit_key', ['unit_key'], unique=False)
        batch_op.create_index('ix_units_sort_key', ['sort_key'], unique=False)
        batch_op.create_index('ix_units_building', ['building'], unique=False)
        batch_op.create_index('ix_units_storey', ['storey'], unique=False)
        batch_op.create_index('ix_units_unit_type', ['unit_type'], unique=False)
        batch_op.create_index('ix_unit_project_sort', ['project_id', 'sort_key'], unique=False)
        batch_op.create_index('ix_unit_project_building_storey', ['project_id', 'building', 'storey'], unique=False)



def _create_unit_commercial() -> None:
    op.create_table(
        'unit_commercial',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('unit_key', sa.String(length=100), nullable=False),
        sa.Column('status', sa.String(length=50), server_default='available', nullable=False),
        sa.Column('price', sa.Float(), nullable=True),
        sa.Column('currency', sa.String(length=20), server_default='AED', nullable=True),
        sa.Column('view', sa.String(length=100), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('source_file', sa.String(length=255), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'unit_key', name='uq_unit_commercial_proj_key'),
    )
    with op.batch_alter_table('unit_commercial', schema=None) as batch_op:
        batch_op.create_index('ix_unit_commercial_project_id', ['project_id'], unique=False)
        batch_op.create_index('ix_unit_commercial_unit_key', ['unit_key'], unique=False)
        batch_op.create_index('ix_unit_commercial_status', ['project_id', 'status'], unique=False)



def _create_commercial_imports() -> None:
    op.create_table(
        'commercial_imports',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('imported_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('user_name', sa.String(length=100), server_default='admin', nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('file_sha256', sa.String(length=64), nullable=False),
        sa.Column('rows_total', sa.Integer(), server_default='0', nullable=False),
        sa.Column('rows_valid', sa.Integer(), server_default='0', nullable=False),
        sa.Column('rows_error', sa.Integer(), server_default='0', nullable=False),
        sa.Column('status', sa.String(length=50), nullable=False),
        sa.Column('report_json', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('commercial_imports', schema=None) as batch_op:
        batch_op.create_index('ix_commercial_imports_project_id', ['project_id'], unique=False)
        batch_op.create_index('ix_commercial_import_project', ['project_id', 'imported_at'], unique=False)


def downgrade() -> None:
    # Dropping a table drops its indexes too; this works whether the tables came from this migration or create_all().
    for name in ('commercial_imports', 'unit_commercial', 'units'):
        if _has_table(name):
            op.drop_table(name)
