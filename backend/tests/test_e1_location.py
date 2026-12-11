"""E1: Project location endpoint for astronomical sun/sky calculations."""
import pytest
from fastapi.testclient import TestClient

from app.database import get_session_factory
from app.main import app
from app.models import ModelFile, Project, User
from app.auth import create_user_session, hash_password


def _session_for(role: str, client: TestClient) -> str:
    db = get_session_factory()()
    try:
        u = User(username=f"e1_{role}", password_hash=hash_password("Passw0rd!x"), role=role)
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
        client.cookies.set("session_id", sess.id)
        return sess.csrf_token
    finally:
        db.close()


def test_location_default_for_ungeoreferenced_project():
    """Un-georeferenced project returns Expo City Dubai default (24.963 N, 55.150 E)."""
    db = get_session_factory()()
    try:
        p = Project(name="Ungeoreferenced Project")
        db.add(p)
        db.commit()
        pid = p.id
    finally:
        db.close()

    client = TestClient(app)
    resp = client.get(f"/api/projects/{pid}/location")
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "default"
    assert data["lat"] == pytest.approx(24.963, abs=0.001)
    assert data["lon"] == pytest.approx(55.150, abs=0.001)
    assert data["true_north_deg"] == pytest.approx(0.0, abs=0.01)


def test_location_sample_a_map_conversion():
    """Sample A model with map conversion (E 500000 / N 2700000 in EPSG:3997) transforms accurately."""
    db = get_session_factory()()
    try:
        p = Project(name="Sample A Project")
        db.add(p)
        db.commit()
        pid = p.id

        m = ModelFile(
            project_id=pid,
            name="Sample A",
            filename="sample_building_a.ifc",
            ifc_path="fake.ifc",
            sha256="fake_sha_sample_a",
            status="ready",
            crs="EPSG:3997",
            easting=500000.0,
            northing=2700000.0,
            elevation=10.0,
            rotation_deg=15.0,
            georef_source="ifc",
        )
        db.add(m)
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    resp = client.get(f"/api/projects/{pid}/location")
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "model_map_conversion"
    # EPSG:3997 E 500000 / N 2700000 converts to ~24.4037° N, 55.3333° E
    assert data["lat"] == pytest.approx(24.4037, abs=0.001)
    assert data["lon"] == pytest.approx(55.3333, abs=0.001)
    assert data["true_north_deg"] == pytest.approx(15.0, abs=0.01)


def test_location_custom_map_conversion_4000000():
    """Map conversion with E 500000 / N 4000000 in EPSG:3997 transforms to ~36.130° N."""
    db = get_session_factory()()
    try:
        p = Project(name="Project 4M")
        db.add(p)
        db.commit()
        pid = p.id

        m = ModelFile(
            project_id=pid,
            name="North Building",
            filename="north.ifc",
            ifc_path="fake_north.ifc",
            sha256="fake_sha_north",
            status="ready",
            crs="EPSG:3997",
            easting=500000.0,
            northing=4000000.0,
            rotation_deg=0.0,
            georef_source="ifc",
        )
        db.add(m)
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    resp = client.get(f"/api/projects/{pid}/location")
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "model_map_conversion"
    assert data["lat"] == pytest.approx(36.1303, abs=0.001)
    assert data["lon"] == pytest.approx(55.3333, abs=0.001)


def test_location_ifc_site_lat_lon():
    """Model with explicit latitude/longitude from IfcSite returns ifc_site source."""
    db = get_session_factory()()
    try:
        p = Project(name="Site LatLon Project")
        db.add(p)
        db.commit()
        pid = p.id

        m = ModelFile(
            project_id=pid,
            name="GPS Building",
            filename="gps.ifc",
            ifc_path="fake_gps.ifc",
            sha256="fake_sha_gps",
            status="ready",
            latitude=25.2048,
            longitude=55.2708,
            rotation_deg=45.0,
            georef_source="site_placement",
        )
        db.add(m)
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    resp = client.get(f"/api/projects/{pid}/location")
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "ifc_site"
    assert data["lat"] == pytest.approx(25.2048, abs=0.0001)
    assert data["lon"] == pytest.approx(55.2708, abs=0.0001)
    assert data["true_north_deg"] == pytest.approx(45.0, abs=0.01)


def test_location_viewer_role_allowed(monkeypatch):
    """Viewer role is permitted to read project location; unauthenticated is rejected when auth enabled."""
    db = get_session_factory()()
    try:
        p = Project(name="Auth Test Project")
        db.add(p)
        db.commit()
        pid = p.id
    finally:
        db.close()

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    anon = TestClient(app)
    assert anon.get(f"/api/projects/{pid}/location").status_code == 401

    viewer = TestClient(app)
    _session_for("viewer", viewer)
    resp = viewer.get(f"/api/projects/{pid}/location")
    assert resp.status_code == 200
    assert resp.json()["source"] == "default"


def test_location_not_found():
    """Non-existent project returns 404."""
    client = TestClient(app)
    resp = client.get("/api/projects/999999/location")
    assert resp.status_code == 404
