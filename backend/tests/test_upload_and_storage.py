from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.sample_generator import create_sample_building

client = TestClient(app)


def test_two_uploads_same_name_different_projects_survive_intact(tmp_path: Path):
    """Test requirement: two uploads named 'Tower.ifc' with different content in two projects both survive intact."""
    # Create two projects
    p1_resp = client.post("/api/projects", json={"name": "Project Alpha"})
    assert p1_resp.status_code == 201
    p1_id = p1_resp.json()["id"]

    p2_resp = client.post("/api/projects", json={"name": "Project Beta"})
    assert p2_resp.status_code == 201
    p2_id = p2_resp.json()["id"]

    # Generate two IFC files with different content
    ifc1_path = tmp_path / "Tower1.ifc"
    create_sample_building(
        filepath=ifc1_path,
        building_name="Tower 1",
        easting=500000.0,
        northing=2700000.0,
        elevation=10.0,
        storeys_count=2,
    )

    ifc2_path = tmp_path / "Tower2.ifc"
    create_sample_building(
        filepath=ifc2_path,
        building_name="Tower 2 Different Content",
        easting=500200.0,
        northing=2700100.0,
        elevation=25.0,
        storeys_count=4,
    )

    # Upload first file as "Tower.ifc" to Project 1
    with open(ifc1_path, "rb") as f1:
        u1_resp = client.post(
            "/api/models/upload",
            data={"project_id": p1_id, "name": "Tower A"},
            files={"file": ("Tower.ifc", f1, "application/octet-stream")},
        )
    assert u1_resp.status_code == 202
    m1_data = u1_resp.json()
    m1_id = m1_data["id"]

    # Upload second file as "Tower.ifc" to Project 2
    with open(ifc2_path, "rb") as f2:
        u2_resp = client.post(
            "/api/models/upload",
            data={"project_id": p2_id, "name": "Tower B"},
            files={"file": ("Tower.ifc", f2, "application/octet-stream")},
        )
    assert u2_resp.status_code == 202
    m2_data = u2_resp.json()
    m2_id = m2_data["id"]

    assert m1_id != m2_id

    # Check files on disk: stored as <model_id>.ifc, never using user filename
    m1_disk_path = settings.uploads_dir / f"{m1_id}.ifc"
    m2_disk_path = settings.uploads_dir / f"{m2_id}.ifc"

    assert m1_disk_path.exists(), f"Expected {m1_disk_path} to exist"
    assert m2_disk_path.exists(), f"Expected {m2_disk_path} to exist"

    # Both files survive intact with their distinct sizes/content
    assert m1_disk_path.stat().st_size == ifc1_path.stat().st_size
    assert m2_disk_path.stat().st_size == ifc2_path.stat().st_size
    assert m1_disk_path.stat().st_size != m2_disk_path.stat().st_size


def test_duplicate_upload_in_same_project_rejected_409(tmp_path: Path):
    """Verify that uploading the exact same file twice to the same project returns 409 Conflict."""
    p_resp = client.post("/api/projects", json={"name": "Duplicate Check Project"})
    project_id = p_resp.json()["id"]

    sample_path = tmp_path / "DuplicateTest.ifc"
    create_sample_building(sample_path, "Duplicate Building")

    with open(sample_path, "rb") as f:
        resp1 = client.post(
            "/api/models/upload",
            data={"project_id": project_id},
            files={"file": ("First.ifc", f, "application/octet-stream")},
        )
    assert resp1.status_code == 202

    # Second upload with same content to the same project
    with open(sample_path, "rb") as f:
        resp2 = client.post(
            "/api/models/upload",
            data={"project_id": project_id},
            files={"file": ("Second.ifc", f, "application/octet-stream")},
        )
    assert resp2.status_code == 409
    assert "Duplicate file already exists" in resp2.json()["detail"]


def test_invalid_header_rejected_400():
    """Verify that a file lacking ISO-10303-21 header is rejected with 400 Bad Request."""
    p_resp = client.post("/api/projects", json={"name": "Header Test Project"})
    project_id = p_resp.json()["id"]

    fake_bytes = b"NOT AN IFC FILE HEADER\nSome plain text content..."
    resp = client.post(
        "/api/models/upload",
        data={"project_id": project_id},
        files={"file": ("invalid.ifc", fake_bytes, "application/octet-stream")},
    )
    assert resp.status_code == 400
    assert "ISO-10303-21" in resp.json()["detail"]


def test_max_upload_size_rejected_413(monkeypatch):
    """Verify that files exceeding the configured limit are rejected with 413."""
    monkeypatch.setenv("MT_MAX_UPLOAD_SIZE_BYTES", "100")  # Limit to 100 bytes

    p_resp = client.post("/api/projects", json={"name": "Size Limit Project"})
    project_id = p_resp.json()["id"]

    large_dummy_ifc = b"ISO-10303-21;\nHEADER;\n" + (b"A" * 200) + b"\nENDSEC;\n"
    resp = client.post(
        "/api/models/upload",
        data={"project_id": project_id},
        files={"file": ("too_large.ifc", large_dummy_ifc, "application/octet-stream")},
    )
    assert resp.status_code == 413


def test_delete_model_removes_db_and_files(tmp_path: Path):
    """Verify DELETE /api/models/{id} removes database rows AND both physical files."""
    p_resp = client.post("/api/projects", json={"name": "Delete Test Project"})
    project_id = p_resp.json()["id"]

    sample_path = tmp_path / "DeleteSample.ifc"
    create_sample_building(sample_path, "Delete Building")

    with open(sample_path, "rb") as f:
        u_resp = client.post(
            "/api/models/upload",
            data={"project_id": project_id},
            files={"file": ("DeleteSample.ifc", f, "application/octet-stream")},
        )
    assert u_resp.status_code == 202
    model_id = u_resp.json()["id"]

    ifc_disk = settings.uploads_dir / f"{model_id}.ifc"
    frag_disk = settings.frags_dir / f"{model_id}.frag"
    assert ifc_disk.exists()

    # Create dummy frag file to test deletion
    frag_disk.write_bytes(b"dummy frag bytes")
    assert frag_disk.exists()

    # Delete model
    del_resp = client.delete(f"/api/models/{model_id}")
    assert del_resp.status_code == 204

    # Assert physical files removed from disk
    assert not ifc_disk.exists()
    assert not frag_disk.exists()

    # Assert DB lookup 404
    get_resp = client.get(f"/api/models/{model_id}")
    assert get_resp.status_code == 404
