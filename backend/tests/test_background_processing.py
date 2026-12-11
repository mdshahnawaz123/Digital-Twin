import time
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.database import get_session_factory
from app.models import Project, ModelFile, Job
from app.sample_generator import create_sample_building
from app.worker import process_next_queued_job, requeue_interrupted_jobs

client = TestClient(app)


def test_upload_returns_202_and_queued_job(tmp_path: Path):
    """Verify upload returns HTTP 202 immediately with status 'uploaded' and creates a queued job."""
    p_resp = client.post("/api/projects", json={"name": "Async Test Project"})
    project_id = p_resp.json()["id"]

    sample_path = tmp_path / "AsyncBuilding.ifc"
    create_sample_building(sample_path, "Async Building")

    with open(sample_path, "rb") as f:
        start_t = time.perf_counter()
        upload_resp = client.post(
            "/api/models/upload",
            data={"project_id": project_id},
            files={"file": ("AsyncBuilding.ifc", f, "application/octet-stream")},
        )
        elapsed = time.perf_counter() - start_t

    # Immediate return under 500ms
    assert elapsed < 0.5
    assert upload_resp.status_code == 202
    model_data = upload_resp.json()
    assert model_data["status"] == "uploaded"
    model_id = model_data["id"]

    # Check job queued in DB
    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        job = db.query(Job).filter(Job.model_id == model_id).first()
        assert job is not None
        assert job.status in ("queued", "running", "completed")

        # Process job to completion
        process_next_queued_job()

        db.refresh(job)
        assert job.status == "completed"

        model = db.get(ModelFile, model_id)
        assert model.status == "ready"
        assert model.element_count > 0
    finally:
        db.close()


def test_interrupted_job_resumes_on_restart_and_ends_ready(tmp_path: Path):
    """Verify that a job left in 'running' state is re-queued on startup and processes to 'ready'."""
    sample_path = tmp_path / "InterruptedBuilding.ifc"
    create_sample_building(sample_path, "Interrupted Building")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        p = Project(name="Crash Recovery Project")
        db.add(p)
        db.commit()

        # Simulate staged file
        permanent_ifc = settings.uploads_dir / "999.ifc"
        permanent_ifc.write_bytes(sample_path.read_bytes())

        # Model stuck in 'extracting'
        model = ModelFile(
            id=999,
            project_id=p.id,
            name="Crash Model",
            filename="crash.ifc",
            ifc_path=str(permanent_ifc),
            sha256="crash_sha256_mock",
            status="extracting",
        )
        db.add(model)
        db.commit()

        # Job stuck in 'running'
        job = Job(
            model_id=model.id,
            kind="process_ifc",
            status="running",
            attempts=1,
        )
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    # Simulate restart: requeue interrupted jobs
    requeued_count = requeue_interrupted_jobs()
    assert requeued_count >= 1

    # Verify job status reset to 'queued'
    db = SessionFactory()
    try:
        j = db.get(Job, job_id)
        assert j.status == "queued"

        # Worker processes the requeued job
        processed = process_next_queued_job()
        assert processed is True

        db.refresh(j)
        assert j.status == "completed"

        m = db.get(ModelFile, 999)
        assert m.status == "ready"
        assert m.element_count > 0
        assert m.frag_path is not None
        assert Path(m.frag_path).exists()
    finally:
        db.close()
