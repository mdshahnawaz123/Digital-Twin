import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import get_db
from app.models import Base, Project, ModelFile, SpatialStructure, PropertyRecord, Viewpoint


@pytest.fixture
def client_and_db(tmp_path):
    db_file = tmp_path / "test_p2.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    session = TestingSessionLocal()

    with TestClient(app) as c:
        yield c, session

    session.close()
    app.dependency_overrides.clear()


def test_buildings_overview_endpoint(client_and_db):
    client, db = client_and_db

    # Setup a project with a model, building, storeys, and spaces
    proj = Project(name="Phase 2 Overview Test", is_confidential=False)
    db.add(proj)
    db.commit()

    model = ModelFile(
        project_id=proj.id,
        name="Tower_P2",
        filename="Tower_P2.ifc",
        ifc_path="fake/path.ifc",
        sha256="fake_sha256_p2",
        status="ready",
        place_x=10.0,
        place_y=0.0,
        place_z=20.0,
        place_rot_deg=45.0,
    )
    db.add(model)
    db.commit()

    bldg = SpatialStructure(
        model_id=model.id,
        global_id="bldg_p2_1",
        kind="building",
        name="Building P2",
    )
    st1 = SpatialStructure(
        model_id=model.id,
        global_id="st_p2_1",
        kind="storey",
        name="Level 01",
        elevation=0.0,
    )
    st2 = SpatialStructure(
        model_id=model.id,
        global_id="st_p2_2",
        kind="storey",
        name="Level 02",
        elevation=4.0,
    )
    sp1 = SpatialStructure(
        model_id=model.id,
        global_id="sp_p2_1",
        kind="space",
        name="Office 101",
        parent_global_id="st_p2_1",
    )
    db.add_all([bldg, st1, st2, sp1])
    db.commit()

    prop = PropertyRecord(
        model_id=model.id,
        global_id="sp_p2_1",
        pset="Dimensions",
        name="Area",
        value_num=75.5,
        unit="m2",
    )
    db.add(prop)
    db.commit()

    res = client.get(f"/api/projects/{proj.id}/buildings-overview")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    item = data[0]
    assert item["model_id"] == model.id
    assert item["building_name"] == "Building P2"
    assert len(item["levels"]) == 2
    assert item["height_range_m"] == 4.0
    assert item["space_count"] == 1
    assert item["total_space_area_sqm"] == 75.5
    assert item["place_x"] == 10.0
    assert item["place_rot_deg"] == 45.0


def test_viewpoints_crud(client_and_db):
    client, db = client_and_db

    proj = Project(name="Phase 2 Viewpoint Test", is_confidential=False)
    db.add(proj)
    db.commit()

    # 1. Create Viewpoint
    payload = {
        "name": "Lobby Camera View",
        "camera_position": {"x": 12.5, "y": 1.7, "z": -4.2},
        "camera_target": {"x": 0.0, "y": 1.5, "z": 0.0},
        "section_plane": {
            "normal": {"x": 0.0, "y": -1.0, "z": 0.0},
            "point": {"x": 0.0, "y": 2.8, "z": 0.0},
            "enabled": True,
        },
        "color_by": "Category",
        "isolated_model_id": None,
        "hidden_element_guids": ["guid_hidden_1"],
    }
    create_res = client.post(f"/api/projects/{proj.id}/viewpoints", json=payload)
    assert create_res.status_code == 201
    vp_data = create_res.json()
    vp_id = vp_data["id"]
    assert vp_data["name"] == "Lobby Camera View"
    assert vp_data["camera_position"]["x"] == 12.5

    # 2. List Viewpoints
    list_res = client.get(f"/api/projects/{proj.id}/viewpoints")
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) == 1
    assert items[0]["id"] == vp_id

    # 3. Get Viewpoint by ID
    get_res = client.get(f"/api/viewpoints/{vp_id}")
    assert get_res.status_code == 200
    assert get_res.json()["name"] == "Lobby Camera View"

    # 4. Delete Viewpoint
    del_res = client.delete(f"/api/viewpoints/{vp_id}")
    assert del_res.status_code == 204

    # Confirm 404 after deletion
    assert client.get(f"/api/viewpoints/{vp_id}").status_code == 404
