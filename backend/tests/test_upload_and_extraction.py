from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.sample_generator import create_sample_building
from app.worker import process_next_queued_job

client = TestClient(app)


def test_upload_and_georeferencing_extraction(tmp_path: Path):
    # 1. Create a project
    proj_resp = client.post("/api/projects", json={"name": "Extraction Project"})
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    # 2. Generate a test IFC file with georeferencing
    sample_ifc = tmp_path / "test_extract_model.ifc"
    create_sample_building(
        filepath=sample_ifc,
        building_name="Test Building Extract",
        easting=500000.0,
        northing=2700000.0,
        elevation=15.5,
        storeys_count=2,
    )
    assert sample_ifc.exists()

    # 3. Upload model (returns 202)
    with open(sample_ifc, "rb") as f:
        upload_resp = client.post(
            "/api/models/upload",
            data={"project_id": project_id, "name": "Custom Model Name"},
            files={"file": ("test_extract_model.ifc", f, "application/octet-stream")},
        )
    assert upload_resp.status_code == 202
    model_data = upload_resp.json()
    model_id = model_data["id"]

    # 4. Process background job
    processed = process_next_queued_job()
    assert processed is True

    # 5. Check completed model
    model_resp = client.get(f"/api/models/{model_id}")
    assert model_resp.status_code == 200
    model_data = model_resp.json()
    assert model_data["status"] == "ready"
    assert model_data["element_count"] > 0
    assert model_data["crs"] == "EPSG:3997"
    assert model_data["easting"] == 500000.0
    assert model_data["northing"] == 2700000.0
    assert model_data["elevation"] == 15.5

    # 6. Download .frag file
    frag_resp = client.get(f"/api/models/{model_id}/frag")
    assert frag_resp.status_code == 200
    assert len(frag_resp.content) > 0

    # 7. List elements
    elements_resp = client.get(f"/api/models/{model_id}/elements?limit=10")
    assert elements_resp.status_code == 200
    elements = elements_resp.json()
    assert len(elements) > 0

    first_elem = elements[0]
    global_id = first_elem["global_id"]

    # 8. Retrieve element scoped by model_id
    elem_resp = client.get(f"/api/models/{model_id}/elements/{global_id}")
    assert elem_resp.status_code == 200
    elem_data = elem_resp.json()
    assert elem_data["global_id"] == global_id
    assert elem_data["model_id"] == model_id
    assert "psets" in elem_data

    # 9. Spatial tree
    tree_resp = client.get(f"/api/models/{model_id}/tree")
    assert tree_resp.status_code == 200
    tree = tree_resp.json()
    assert len(tree) > 0
    site_node = tree[0]
    assert site_node["kind"] == "site"
    assert len(site_node["children"]) > 0
    bldg_node = site_node["children"][0]
    assert bldg_node["kind"] == "building"
    assert len(bldg_node["children"]) > 0
