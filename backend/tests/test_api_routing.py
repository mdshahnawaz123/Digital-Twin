from fastapi.testclient import TestClient
from app.main import app, dist_dir

client = TestClient(app)


def test_api_projects_returns_json_while_web_dist_exists():
    """Verify that /api/projects returns JSON application data, not shaded by StaticFiles mount at /."""
    assert dist_dir.exists(), "web/dist must exist for this test"
    assert (dist_dir / "index.html").exists(), "web/dist/index.html must exist for this test"

    # API request
    response = client.get("/api/projects")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    data = response.json()
    assert isinstance(data, list)

    # Static root request should return HTML
    root_response = client.get("/")
    assert root_response.status_code == 200
    assert root_response.headers["content-type"].startswith("text/html")
    assert "Masterplan Twin" in root_response.text


def test_project_crud_api():
    # Create project
    create_resp = client.post(
        "/api/projects",
        json={"name": "Downtown Masterplan", "description": "Phase 1 Development"},
    )
    assert create_resp.status_code == 201
    project_data = create_resp.json()
    assert project_data["name"] == "Downtown Masterplan"
    project_id = project_data["id"]

    # List projects
    list_resp = client.get("/api/projects")
    assert list_resp.status_code == 200
    projects = list_resp.json()
    assert any(p["id"] == project_id for p in projects)

    # Get project by ID
    get_resp = client.get(f"/api/projects/{project_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == "Downtown Masterplan"
