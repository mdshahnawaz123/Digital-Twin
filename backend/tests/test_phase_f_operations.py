"""Tests for Phase F: Operations, Reliability, Backup/Restore, Diagnostics, and Logging."""

import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_session_factory, get_engine
from app.models import Base, Project, ModelFile
from app.main import app
from app.cli import cmd_backup, cmd_restore
from app.diagnostics import perform_integrity_check
from app.logging_config import setup_structured_logging


@pytest.fixture
def client():
    return TestClient(app)


def test_scripts_smoke():
    """Verify that all Phase F PowerShell operational scripts exist and are well-formed."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    scripts_dir = repo_root / "scripts"
    assert scripts_dir.is_dir(), "scripts/ directory must exist"

    start_script = scripts_dir / "start.ps1"
    stop_script = scripts_dir / "stop.ps1"
    run_tests_script = scripts_dir / "run_tests.ps1"

    for script in (start_script, stop_script, run_tests_script):
        assert script.is_file(), f"{script.name} must exist"
        content = script.read_text(encoding="utf-8")
        assert len(content) > 50, f"{script.name} must not be empty"

    assert "uvicorn" in start_script.read_text(encoding="utf-8")
    assert "8810" in stop_script.read_text(encoding="utf-8")
    assert "pytest" in run_tests_script.read_text(encoding="utf-8")


def test_health_details_endpoint(client):
    """GET /api/health/details must return complete diagnostic and telemetry information."""
    resp = client.get("/api/health/details")
    assert resp.status_code == 200
    data = resp.json()

    # 1. Database
    assert "database" in data
    assert data["database"]["status"] == "connected"
    assert "size_bytes" in data["database"]

    # 2. Disk usage
    assert "disk_usage" in data
    disk = data["disk_usage"]
    for key in ("total_bytes", "free_bytes", "used_bytes", "db_size_bytes", "uploads_size_bytes", "frags_size_bytes"):
        assert key in disk, f"Missing {key} in disk_usage"

    # 3. Worker queue
    assert "worker_queue" in data
    queue = data["worker_queue"]
    for key in ("pending", "processing", "completed", "failed"):
        assert key in queue, f"Missing {key} in worker_queue"

    # 4. LLM usage today
    assert "llm_usage_today" in data
    llm = data["llm_usage_today"]
    for key in ("requests", "input_tokens", "output_tokens", "estimated_cost_usd"):
        assert key in llm, f"Missing {key} in llm_usage_today"

    # 5. Version info
    assert "version_info" in data
    versions = data["version_info"]
    assert versions["app_version"] == "0.1.0"
    assert "git_sha" in versions
    assert "python_version" in versions
    assert "node_version" in versions

    # 6. Integrity check
    assert "integrity" in data
    assert "valid" in data["integrity"]
    assert "missing_files" in data["integrity"]
    assert "unregistered_files" in data["integrity"]

    # 7. Recent errors
    assert "recent_errors" in data
    assert isinstance(data["recent_errors"], list)


@pytest.mark.skipif(bool(os.environ.get("MT_TEST_PG_URL")), reason="SQLite file backup; PostgreSQL uses pg_dump (see next test)")
def test_backup_and_restore_round_trip(tmp_path, monkeypatch):
    """Verifies that cmd_backup creates a complete zip and cmd_restore brings back DB and files."""
    test_data_dir = tmp_path / "op_data"
    test_data_dir.mkdir(parents=True)
    monkeypatch.setenv("MT_DATA_DIR", str(test_data_dir))
    settings.ensure_directories()

    engine = get_engine()
    Base.metadata.create_all(engine)
    SessionFactory = get_session_factory()
    db = SessionFactory()

    # Create dummy IFC and frag files
    dummy_ifc = settings.uploads_dir / "test_model.ifc"
    dummy_ifc.write_text("ISO-10303-21; DUMMY IFC CONTENT; END-ISO-10303-21;", encoding="utf-8")

    dummy_frag = settings.frags_dir / "sha_abc123.frag"
    dummy_frag.write_bytes(b"\x00\x01\x02\x03FRAG_BINARY_BYTES")

    # Add project and model to DB
    proj = Project(name="Backup Test Project")
    db.add(proj)
    db.commit()

    model = ModelFile(
        project_id=proj.id,
        name="Building Backup",
        filename="test_model.ifc",
        ifc_path=str(dummy_ifc),
        sha256="sha_abc123",
        status="ready",
    )
    db.add(model)
    db.commit()
    model_id = model.id
    db.close()

    # 1. Execute Backup
    class BackupArgs:
        output_dir = str(test_data_dir / "backups")

    backup_path = cmd_backup(BackupArgs())
    assert backup_path.exists()
    assert backup_path.name.endswith(".zip")

    # 2. Simulate data loss: delete model record, delete frag file, delete IFC file
    db = SessionFactory()
    m_del = db.get(ModelFile, model_id)
    db.delete(m_del)
    db.commit()
    db.close()

    if dummy_frag.exists():
        dummy_frag.unlink()
    if dummy_ifc.exists():
        dummy_ifc.unlink()

    assert not dummy_frag.exists()
    assert not dummy_ifc.exists()

    # 3. Execute Restore
    class RestoreArgs:
        backup_zip = str(backup_path)
        yes = True
        force = True

    cmd_restore(RestoreArgs())

    # 4. Verify restored state
    assert dummy_frag.exists()
    assert dummy_frag.read_bytes() == b"\x00\x01\x02\x03FRAG_BINARY_BYTES"
    assert dummy_ifc.exists()

    db = SessionFactory()
    restored_model = db.get(ModelFile, model_id)
    assert restored_model is not None
    assert restored_model.name == "Building Backup"
    assert restored_model.sha256 == "sha_abc123"
    db.close()


def test_log_scrubbing(tmp_path):
    """SensitiveDataScrubberFilter must scrub API keys, passwords, and tokens."""
    logs_dir = tmp_path / "test_logs"
    logs_dir.mkdir(parents=True)
    logger = setup_structured_logging(logs_dir)

    try:
        raw_message = (
            "Connecting provider=google key=AIzaSyA_bC1234567890123456789012345678 "
            "password=SecretMasterPassword123 session=sess_token_abcdef12345 token=bearer_tok_9988"
        )
        logger.info(raw_message)

        # Flush handlers
        for h in logger.handlers:
            h.flush()
            if hasattr(h, "stream") and hasattr(h.stream, "flush"):
                try:
                    h.stream.flush()
                except Exception:
                    pass

        # Read log file
        log_file = logs_dir / "masterplan.log"
        assert log_file.exists()
        content = log_file.read_text(encoding="utf-8")

        assert "AIzaSy" not in content
        assert "SecretMasterPassword123" not in content
        assert "sess_token_abcdef12345" not in content
        assert "bearer_tok_9988" not in content

        assert "[REDACTED]" in content
    finally:
        for h in list(logger.handlers):
            h.close()
            logger.removeHandler(h)


def test_integrity_check_detects_missing_and_unregistered_files(tmp_path, monkeypatch):
    """Integrity check must detect missing IFC/frag files and unregistered orphan files."""
    test_data = tmp_path / "integrity_data"
    test_data.mkdir()
    monkeypatch.setenv("MT_DATA_DIR", str(test_data))
    settings.ensure_directories()

    engine = get_engine()
    Base.metadata.create_all(engine)
    SessionFactory = get_session_factory()
    db = SessionFactory()

    # DB model pointing to missing IFC file
    proj = Project(name="Integrity Project")
    db.add(proj)
    db.commit()

    missing_model = ModelFile(
        project_id=proj.id,
        name="Missing Model",
        filename="nonexistent.ifc",
        ifc_path=str(settings.uploads_dir / "nonexistent.ifc"),
        sha256="sha_nonexistent",
        status="ready",
    )
    db.add(missing_model)
    db.commit()

    # Create orphan upload file not in DB
    orphan_ifc = settings.uploads_dir / "orphan_upload.ifc"
    orphan_ifc.write_text("ORPHAN", encoding="utf-8")

    # Create orphan frag not in DB
    orphan_frag = settings.frags_dir / "orphan_frag.frag"
    orphan_frag.write_bytes(b"ORPHAN_FRAG")

    result = perform_integrity_check(db)
    db.close()

    assert result["valid"] is False
    assert len(result["missing_files"]) >= 1
    assert any(m["name"] == "Missing Model" for m in result["missing_files"])
    assert len(result["unregistered_files"]) >= 2
    assert any("orphan_upload" in u["path"] for u in result["unregistered_files"])
    assert any("orphan_frag" in u["path"] for u in result["unregistered_files"])


def test_backup_and_restore_refuse_a_server_database(monkeypatch):
    """Platform F1: on PostgreSQL the SQLite-file backup must stop with a clear message, never hang or half-run."""
    monkeypatch.setenv("MT_DATABASE_URL", "postgresql+psycopg://user@db.invalid/x")

    class A:
        output_dir = None
        backup_zip = __file__
        force = False

    for fn in (cmd_backup, cmd_restore):
        with pytest.raises(SystemExit) as e:
            fn(A())
        assert e.value.code == 2
