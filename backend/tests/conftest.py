import os
import tempfile
from pathlib import Path
import pytest

from app.config import get_repo_root, settings
from app.database import get_engine
from app.models import Base

# Module-level safety setup: execute immediately when conftest.py is imported by pytest,
# before any test module is imported or any module-level client is instantiated.
_REPO_DATA_DIR = (get_repo_root() / "data").resolve()
_RAW_DATA_DIR = os.environ.get("MT_DATA_DIR")

if _RAW_DATA_DIR and Path(_RAW_DATA_DIR).resolve() == _REPO_DATA_DIR:
    raise RuntimeError(
        f"SAFETY GUARD TRIGGERED: Refusing to run tests with MT_DATA_DIR pointing to real repo data: {_RAW_DATA_DIR}"
    )

if not _RAW_DATA_DIR:
    _SESSION_TEMP_DATA_DIR = Path(tempfile.mkdtemp(prefix="mt_test_session_data_")).resolve()
    os.environ["MT_DATA_DIR"] = str(_SESSION_TEMP_DATA_DIR)


def pytest_configure(config):
    """Hard safety guard: refuse to run pytest if MT_DATA_DIR points to real repo data directory."""
    active_data = settings.data_dir.resolve()
    if active_data == _REPO_DATA_DIR:
        raise RuntimeError(
            f"SAFETY GUARD TRIGGERED: Refusing to run tests with MT_DATA_DIR pointing to real repo data: {active_data}"
        )


# Platform F1: with MT_TEST_PG_URL (a PostgreSQL server URL, e.g. postgresql+psycopg://postgres@/postgres?host=/tmp)
# every test gets its own empty schema on that server instead of its own SQLite file. Never a real database.
_TEST_PG_URL = os.environ.get("MT_TEST_PG_URL", "").strip()


def _pg_schema_url(base: str, schema: str) -> str:
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}options=-csearch_path%3D{schema}"


@pytest.fixture(autouse=True)
def isolate_test_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Ensure every test runs against an isolated temporary MT_DATA_DIR, never touching the real repo data directory."""
    test_data_dir = tmp_path / "test_data"
    test_data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MT_DATA_DIR", str(test_data_dir))
    schema = None
    if _TEST_PG_URL:
        import uuid

        from sqlalchemy import create_engine, text

        schema = "t_" + uuid.uuid4().hex[:16]
        admin = create_engine(_TEST_PG_URL)
        with admin.begin() as c:
            c.execute(text(f"CREATE SCHEMA {schema}"))
        admin.dispose()
        monkeypatch.setenv("MT_DATABASE_URL", _pg_schema_url(_TEST_PG_URL, schema))
    settings.ensure_directories()
    engine = get_engine()
    Base.metadata.create_all(engine)
    yield test_data_dir
    if schema:
        from sqlalchemy import create_engine, text

        from app.database import dispose_engine

        dispose_engine(_pg_schema_url(_TEST_PG_URL, schema))
        admin = create_engine(_TEST_PG_URL)
        with admin.begin() as c:
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()

