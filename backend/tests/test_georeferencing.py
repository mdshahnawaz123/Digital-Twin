import math
from fastapi.testclient import TestClient

from app.main import app
from app.models import Project, ModelFile
from app.worker import calculate_rotation_deg
from app.database import get_session_factory

client = TestClient(app)


def test_rotation_unit_angles():
    """Unit tests for 0°, 30°, and 90° rotations as required by Step 1B."""
    # 0 degrees: XAxis = (1.0, 0.0)
    rot_0 = calculate_rotation_deg(1.0, 0.0)
    assert rot_0 == 0.0

    # 30 degrees: XAxis = (cos(30°), sin(30°))
    cos_30 = math.cos(math.radians(30))
    sin_30 = math.sin(math.radians(30))
    rot_30 = calculate_rotation_deg(cos_30, sin_30)
    assert abs(rot_30 - 30.0) < 0.001

    # 90 degrees: XAxis = (0.0, 1.0)
    rot_90 = calculate_rotation_deg(0.0, 1.0)
    assert rot_90 == 90.0

    # Missing both abscissa and ordinate -> 0.0
    assert calculate_rotation_deg(None, None) == 0.0


def test_patch_model_placement():
    """Verify PATCH /api/models/{id}/placement updates offsets and sets georef_source='manual'."""
    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        p = Project(name="Placement Project")
        db.add(p)
        db.commit()

        m = ModelFile(
            project_id=p.id,
            name="Manual Model",
            filename="manual.ifc",
            ifc_path="/tmp/manual.ifc",
            sha256="dummy_sha_placement",
            status="ready",
            place_x=0.0,
            place_y=0.0,
            place_z=0.0,
            place_rot_deg=0.0,
            georef_source="none",
        )
        db.add(m)
        db.commit()
        model_id = m.id
    finally:
        db.close()

    patch_resp = client.patch(
        f"/api/models/{model_id}/placement",
        json={
            "place_x": 125.5,
            "place_y": -45.0,
            "place_z": 3.2,
            "place_rot_deg": 45.0,
        },
    )
    assert patch_resp.status_code == 200
    data = patch_resp.json()
    assert data["place_x"] == 125.5
    assert data["place_y"] == -45.0
    assert data["place_z"] == 3.2
    assert data["place_rot_deg"] == 45.0
    assert data["georef_source"] == "manual"
