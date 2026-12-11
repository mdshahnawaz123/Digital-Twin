"""Platform F3 step 2: uploaded IFC files and 3D fragment files in the firm's storage.
Cloud mode (S3, mocked with moto): upload and conversion put both files in the store under the firm's prefix; a
server without the files on its disk serves the 3D model and reads the IFC from the store; delete removes them.
Local mode (the in-house install): nothing is copied a second time."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_session_factory
from app.main import app
from app.models import ModelFile, Organisation, Project
from app.sample_generator import generate_all_samples
from app.unit_rules import resolve_ifc_path
from app.worker import process_model_job


@pytest.fixture
def project():
    db = get_session_factory()()
    try:
        org = Organisation(name="F3 firm")
        db.add(org)
        db.commit()
        p = Project(name="F3 models", org_id=org.id)
        db.add(p)
        db.commit()
        return p.id, org.id
    finally:
        db.close()


def _upload(c, pid, tmp_path):
    fp = Path(generate_all_samples(tmp_path / "s")["A"]["filepath"])
    r = c.post("/api/models/upload", data={"project_id": str(pid)}, files={"file": (fp.name, fp.read_bytes(), "application/octet-stream")})
    assert r.status_code == 202, r.text
    return r.json()["id"], fp.read_bytes()


def test_cloud_storage_round_trip(project, tmp_path, monkeypatch):
    moto = pytest.importorskip("moto")
    import boto3

    pid, org = project
    for k, v in {"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_DEFAULT_REGION": "me-central-1",
                 "MT_STORAGE": "s3", "MT_S3_BUCKET": "mt-models", "MT_S3_PREFIX": "plat"}.items():
        monkeypatch.setenv(k, v)
    with moto.mock_aws():
        s3 = boto3.client("s3", region_name="me-central-1")
        s3.create_bucket(Bucket="mt-models", CreateBucketConfiguration={"LocationConstraint": "me-central-1"})
        c = TestClient(app)
        mid, ifc_bytes = _upload(c, pid, tmp_path)
        base = f"plat/firms/{org}/projects/{pid}/models/{mid}/"
        keys = lambda: sorted(o["Key"] for o in s3.list_objects_v2(Bucket="mt-models").get("Contents", []))  # noqa: E731
        assert keys() == [base + "source.ifc"]
        db = get_session_factory()()
        try:
            process_model_job(mid, db)
            m = db.get(ModelFile, mid)
            assert m.status == "ready", m.error_text
            assert keys() == [base + "model.frag", base + "source.ifc"]
            frag_bytes = Path(m.frag_path).read_bytes()
            # a second server: the files are not on its disk
            Path(m.ifc_path).unlink()
            Path(m.frag_path).unlink()
            r = c.get(f"/api/models/{mid}/frag")
            assert r.status_code == 200 and r.content == frag_bytes
            p = resolve_ifc_path(m)
            assert p is not None and p.read_bytes() == ifc_bytes and "cache" in str(p)
            # reprocessing on that server reads the IFC from the store too
            process_model_job(mid, db)
            assert db.get(ModelFile, mid).status == "ready"
        finally:
            db.close()
        assert c.delete(f"/api/models/{mid}").status_code == 204
        assert keys() == []


def test_local_storage_makes_no_second_copy(project, tmp_path):
    pid, _ = project
    c = TestClient(app)
    mid, _ = _upload(c, pid, tmp_path)
    db = get_session_factory()()
    try:
        process_model_job(mid, db)
        assert db.get(ModelFile, mid).status == "ready"
    finally:
        db.close()
    assert c.get(f"/api/models/{mid}/frag").status_code == 200
    store_models = list((settings.data_dir / "store").glob("**/models/**/*")) if (settings.data_dir / "store").exists() else []
    assert store_models == []
