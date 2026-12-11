from pathlib import Path
from app.config import settings, Settings, get_repo_root


def test_config_paths(isolate_test_data_dir: Path, monkeypatch):
    monkeypatch.delenv("MT_DATABASE_URL", raising=False)  # the default, whatever database the suite runs on
    assert settings.data_dir == isolate_test_data_dir.resolve()
    assert settings.db_dir == isolate_test_data_dir / "db"
    assert settings.database_file == isolate_test_data_dir / "db" / "masterplan.sqlite"
    assert settings.database_url == f"sqlite:///{(isolate_test_data_dir / 'db' / 'masterplan.sqlite').as_posix()}"

    settings.ensure_directories()
    assert (isolate_test_data_dir / "db").exists()
    assert (isolate_test_data_dir / "uploads").exists()
    assert (isolate_test_data_dir / "frags").exists()


def test_default_repo_root(monkeypatch):
    monkeypatch.delenv("MT_DATA_DIR", raising=False)
    fresh_settings = Settings()
    expected_root = get_repo_root()
    assert fresh_settings.data_dir == (expected_root / "data").resolve()


def test_database_url_override(monkeypatch):
    """Platform F1: MT_DATABASE_URL selects a server database; SQLite stays the default."""
    monkeypatch.setenv("MT_DATABASE_URL", "postgresql+psycopg://u@h/db")
    assert settings.database_url == "postgresql+psycopg://u@h/db" and not settings.is_sqlite
    monkeypatch.delenv("MT_DATABASE_URL")
    assert settings.database_url.startswith("sqlite:///") and settings.is_sqlite
