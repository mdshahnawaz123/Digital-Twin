from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session_factory
from app.models import Project, ModelFile, Element, PropertyRecord

client = TestClient(app)


def test_scoped_element_lookup_same_global_id_different_models():
    """Verify GET /api/models/{model_id}/elements/{global_id} is scoped and unscoped endpoint is gone."""
    # Ensure unscoped endpoint returns 404
    unscoped_resp = client.get("/api/elements/ANY_GLOBAL_ID")
    assert unscoped_resp.status_code == 404

    SessionFactory = get_session_factory()
    db = SessionFactory()
    shared_global_id = "SHARED_GUID_XYZ_123"

    try:
        p = Project(name="Scoped Elements Project")
        db.add(p)
        db.commit()

        # Model 1
        m1 = ModelFile(
            project_id=p.id,
            name="Model 1",
            filename="m1.ifc",
            ifc_path="/tmp/m1.ifc",
            sha256="sha_m1",
            status="ready",
        )
        # Model 2
        m2 = ModelFile(
            project_id=p.id,
            name="Model 2",
            filename="m2.ifc",
            ifc_path="/tmp/m2.ifc",
            sha256="sha_m2",
            status="ready",
        )
        db.add_all([m1, m2])
        db.commit()

        # Element in Model 1 with shared_global_id
        e1 = Element(
            model_id=m1.id,
            global_id=shared_global_id,
            express_id=101,
            ifc_type="IfcWall",
            name="Model 1 Wall",
            storey="Level 1",
            building="Building Alpha",
        )
        # Element in Model 2 with exact same shared_global_id but different data
        e2 = Element(
            model_id=m2.id,
            global_id=shared_global_id,
            express_id=202,
            ifc_type="IfcSlab",
            name="Model 2 Slab",
            storey="Ground Floor",
            building="Building Beta",
        )
        db.add_all([e1, e2])
        db.commit()

        # Add distinct properties
        p1 = PropertyRecord(
            model_id=m1.id,
            global_id=shared_global_id,
            pset="Pset_WallCommon",
            name="FireRating",
            value_text="2HR",
        )
        p2 = PropertyRecord(
            model_id=m2.id,
            global_id=shared_global_id,
            pset="MP_Unit",
            name="Bedrooms",
            value_num=3.0,
            value_text="3",
        )
        db.add_all([p1, p2])
        db.commit()

        m1_id = m1.id
        m2_id = m2.id

    finally:
        db.close()

    # Query element scoped to Model 1
    resp1 = client.get(f"/api/models/{m1_id}/elements/{shared_global_id}")
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1["model_id"] == m1_id
    assert data1["name"] == "Model 1 Wall"
    assert data1["ifc_type"] == "IfcWall"
    assert data1["express_id"] == 101
    assert "Pset_WallCommon" in data1["psets"]
    assert data1["psets"]["Pset_WallCommon"]["FireRating"] == "2HR"
    assert "MP_Unit" not in data1["psets"]

    # Query element scoped to Model 2
    resp2 = client.get(f"/api/models/{m2_id}/elements/{shared_global_id}")
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["model_id"] == m2_id
    assert data2["name"] == "Model 2 Slab"
    assert data2["ifc_type"] == "IfcSlab"
    assert data2["express_id"] == 202
    assert "MP_Unit" in data2["psets"]
    assert data2["psets"]["MP_Unit"]["Bedrooms"] == 3.0
    assert "Pset_WallCommon" not in data2["psets"]
