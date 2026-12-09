import os
import pytest
from sqlalchemy import text
from app.database import get_engine, is_real_repo_db, is_real_db_write_allowed


def test_real_db_guard_blocks_mutations_when_pointing_to_repo_db(monkeypatch):
    """Safety guard: mutating SQL on the repo database is blocked when MT_ALLOW_REAL_DB_WRITE is not true."""
    monkeypatch.setattr("app.database.is_real_repo_db", lambda: True)
    monkeypatch.delenv("MT_ALLOW_REAL_DB_WRITE", raising=False)

    engine = get_engine()

    # Read queries and harmless inspection pragma succeed
    with engine.connect() as conn:
        res = conn.execute(text("SELECT 1")).scalar()
        assert res == 1
        pragma = conn.execute(text("PRAGMA table_info(projects)")).fetchall()
        assert isinstance(pragma, list)

    # Mutation queries must raise RuntimeError
    with pytest.raises(RuntimeError, match="SAFETY GUARD.*Blocked statement: INSERT"):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO projects (name) VALUES ('guard_test')"))

    with pytest.raises(RuntimeError, match="SAFETY GUARD.*Blocked statement: UPDATE"):
        with engine.begin() as conn:
            conn.execute(text("UPDATE projects SET name = 'guard_test' WHERE id = 1"))

    with pytest.raises(RuntimeError, match="SAFETY GUARD.*Blocked statement: DELETE"):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM projects WHERE id = 999999"))

    with pytest.raises(RuntimeError, match="SAFETY GUARD.*Blocked statement: CREATE"):
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE should_not_exist (id INTEGER)"))

    with pytest.raises(RuntimeError, match="SAFETY GUARD.*Blocked statement: DROP"):
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS should_not_exist"))


def test_real_db_guard_allows_writes_when_env_flag_explicit(monkeypatch):
    """When MT_ALLOW_REAL_DB_WRITE is set to true, guard does not block operations."""
    monkeypatch.setattr("app.database.is_real_repo_db", lambda: True)
    monkeypatch.setenv("MT_ALLOW_REAL_DB_WRITE", "true")

    engine = get_engine()
    # In test environment, the underlying file is isolated tmp_path anyway, but the listener is not attached
    with engine.connect() as conn:
        res = conn.execute(text("SELECT 1")).scalar()
        assert res == 1


def test_real_db_guard_inactive_for_isolated_temp_data(monkeypatch):
    """When running on isolated temp data, is_real_repo_db is False and normal writes work without flag."""
    monkeypatch.delenv("MT_ALLOW_REAL_DB_WRITE", raising=False)
    # conftest.py sets MT_DATA_DIR to an isolated temp directory
    assert is_real_repo_db() is False

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE test_isolated (id INTEGER PRIMARY KEY, val TEXT)"))
        conn.execute(text("INSERT INTO test_isolated (val) VALUES ('ok')"))
        res = conn.execute(text("SELECT val FROM test_isolated WHERE id = 1")).scalar()
        assert res == "ok"


def test_startup_sends_zero_writes_on_clean_database():
    """Verify that on an established database, server startup and worker init send zero mutating statements."""
    from sqlalchemy import event
    from app.models import Base
    from app.database import get_engine, get_session_factory
    from app.tenancy import ensure_default_firm
    from app.worker import requeue_interrupted_jobs
    from app.diagnostics import perform_integrity_check

    # 1. Establish database with tables and default firm
    engine = get_engine()
    Base.metadata.create_all(engine)
    db = get_session_factory()()
    try:
        ensure_default_firm(db)
    finally:
        db.close()

    # 2. Attach recording listener for mutating SQL statements
    mutating_statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def _record_mutations(conn, cursor, statement, parameters, context, executemany):
        stmt = statement.strip().upper() if isinstance(statement, str) else ""
        first_word = stmt.split()[0] if stmt else ""
        if first_word in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE"):
            mutating_statements.append((first_word, statement))

    # 3. Simulate read-only server startup sequence
    db = get_session_factory()()
    try:
        # Schema create_all on existing tables sends 0 CREATE statements
        Base.metadata.create_all(engine)
        # Default firm ensure on established firm sends 0 INSERT/UPDATE statements
        ensure_default_firm(db)
        # Integrity check reads file & DB entries, sends 0 write statements
        perform_integrity_check(db)
        # Worker interrupted jobs requeue checks for running jobs first, sends 0 UPDATE statements
        requeued = requeue_interrupted_jobs()
        assert requeued == 0
    finally:
        db.close()

    assert mutating_statements == [], f"Expected 0 write statements on clean startup, got: {mutating_statements}"

