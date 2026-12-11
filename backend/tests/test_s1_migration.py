"""S1: the units/commercial migration must work on a database whose tables were already made by create_all()
(the app runs create_all at start-up), and must downgrade/upgrade cleanly."""
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from app.database import get_engine

BACKEND = Path(__file__).resolve().parents[1]
S1_TABLES = {"units", "unit_commercial", "commercial_imports"}


def _cfg() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return cfg


def _tables() -> set:
    return set(sa.inspect(get_engine()).get_table_names())


def _version() -> str:
    with get_engine().connect() as c:
        return c.exec_driver_sql("select version_num from alembic_version").scalar()


def test_upgrade_after_create_all_then_downgrade_and_upgrade_again():
    # The autouse fixture has already run Base.metadata.create_all(): the S1 tables exist, like on the owner's PC,
    # while Alembic still records the previous revision.
    assert S1_TABLES <= _tables()
    cfg = _cfg()
    command.stamp(cfg, "2a3b4c5d6e7f")
    command.upgrade(cfg, "3b4c5d6e7f8a")  # must not fail with "table already exists"
    assert _version() == "3b4c5d6e7f8a"
    assert S1_TABLES <= _tables()

    command.downgrade(cfg, "2a3b4c5d6e7f")
    assert not (S1_TABLES & _tables())
    assert _version() == "2a3b4c5d6e7f"

    command.upgrade(cfg, "3b4c5d6e7f8a")
    assert S1_TABLES <= _tables()
    cols = {c["name"] for c in sa.inspect(get_engine()).get_columns("units")}
    assert {"unit_key", "key_source", "member_element_guids", "sort_key"} <= cols


def test_whole_chain_to_head_on_a_create_all_database():
    """Every migration after S1 (M1 kpi_snapshots, D1 health note, ...) must also work on the owner's database,
    where start-up create_all() already made the newest tables/columns."""
    from alembic.script import ScriptDirectory

    cfg = _cfg()
    head = ScriptDirectory.from_config(cfg).get_current_head()
    command.stamp(cfg, "2a3b4c5d6e7f")
    command.upgrade(cfg, "head")
    assert _version() == head
    command.downgrade(cfg, "2a3b4c5d6e7f")
    assert _version() == "2a3b4c5d6e7f"
    command.upgrade(cfg, "head")
    assert _version() == head
