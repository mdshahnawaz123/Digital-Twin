import os
from pathlib import Path
from typing import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session

from app.config import settings, get_repo_root

_ENGINES: dict = {}


def is_real_repo_db() -> bool:
    """Return True if the active database points to the repository's real data/db/masterplan.sqlite."""
    try:
        repo_data = (get_repo_root() / "data").resolve()
        if settings.data_dir.resolve() == repo_data:
            return True
        repo_db = (repo_data / "db" / "masterplan.sqlite").resolve()
        if settings.database_file.resolve() == repo_db:
            return True
        if settings.is_sqlite:
            clean_path = settings.database_url.replace("sqlite:///", "").split("?")[0]
            if Path(clean_path).resolve() == repo_db:
                return True
    except Exception:
        pass
    return False


def is_real_db_write_allowed() -> bool:
    return os.environ.get("MT_ALLOW_REAL_DB_WRITE", "").strip().lower() in ("true", "1", "yes")


def _attach_readonly_guard(engine):
    """Safety guard: intercept and block mutating SQL statements targeting the real repo database."""
    @event.listens_for(engine, "before_cursor_execute")
    def _block_mutations(conn, cursor, statement, parameters, context, executemany):
        if is_real_db_write_allowed():
            return
        stmt = statement.strip().upper() if isinstance(statement, str) else ""
        first_word = stmt.split()[0] if stmt else ""
        if first_word in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE", "PRAGMA"):
            # Allow harmless SQLite introspection PRAGMAs
            if first_word == "PRAGMA" and any(
                w in stmt for w in ("TABLE_INFO", "INDEX_LIST", "FOREIGN_KEY_LIST", "COLLATION_LIST", "DATABASE_LIST")
            ):
                return
            raise RuntimeError(
                f"SAFETY GUARD: Mutating data/db/masterplan.sqlite is prohibited outside authorized server execution. "
                f"Blocked statement: {first_word}. "
                "To isolate tests or ad-hoc scripts, set MT_DATA_DIR to a temporary directory. "
                "To explicitly allow real database writes, set MT_ALLOW_REAL_DB_WRITE=true."
            )


def get_engine():
    settings.ensure_directories()
    url = settings.database_url
    if url.startswith("sqlite"):
        # unchanged in-house behaviour: a light engine per call on the local SQLite file
        # timeout: a writer or reader that finds the file locked waits (up to 60 s) instead of failing after 5 s with
        # "database is locked" (seen when IFC files were imported while another model was being processed)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 60})
        if is_real_repo_db() and not is_real_db_write_allowed():
            _attach_readonly_guard(engine)
        if os.getenv("MT_HOSTED", "").strip() == "1":          # web version: what is changed or deleted is overwritten in the file too
            event.listen(engine, "connect", lambda dbapi, _record: dbapi.execute("PRAGMA secure_delete=ON"))
        return engine
    # server databases (PostgreSQL): one pooled engine per URL for the whole process
    eng = _ENGINES.get(url)
    if eng is None:
        eng = create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)
        _ENGINES[url] = eng
    return eng


def dispose_engine(url: str) -> None:
    """Close the pooled engine for a URL (tests drop their schema afterwards)."""
    eng = _ENGINES.pop(url, None)
    if eng is not None:
        eng.dispose()


def get_session_factory():
    engine = get_engine()
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency for database sessions."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
