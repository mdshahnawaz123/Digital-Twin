"""Concepts are placed on the site from the plot's map location (REA Spacio site.origin) when the project grid is known,
or by hand. 2026-11-09."""
import io
import json
import math
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.concepts import auto_placement, project_epsg
from app.database import get_session_factory
from app.main import app
from app.models import Project, User

FIX = Path(__file__).parent / "fixtures" / "concepts"
GEO = (FIX / "tower_geo.concept.json").read_bytes()  # tower_v1 with site.origin (24.9632, 55.1497), re-hashed by Spacio
V1 = (FIX / "tower_v1.concept.json").read_bytes()    # no map location
LAT, LON = 24.9632, 55.1497
pyproj = pytest.importorskip("pyproj")
TO_DLTM = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3997", always_xy=True)
E_PLOT, N_PLOT = TO_DLTM.transform(LON, LAT)


class P:  # a project-like object for the unit tests
    def __init__(self, e, n, crs):
        self.origin_easting, self.origin_northing, self.origin_crs = e, n, crs


def test_project_grid_names():
    assert project_epsg("EPSG:3997") == "EPSG:3997" and project_epsg("3997") == "EPSG:3997"
    assert project_epsg("Dubai Local TM (DLTM)") == "EPSG:3997"
    assert project_epsg("Revit Shared Coordinates") is None and project_epsg(None) is None and project_epsg("") is None


def test_map_location_lands_where_the_grid_says():
    pkg = json.loads(GEO)
    at = auto_placement(pkg, P(E_PLOT, N_PLOT, "EPSG:3997"))
    assert at["source"] == "map" and abs(at["x"]) < 0.01 and abs(at["y"]) < 0.01, at
    off = auto_placement(pkg, P(E_PLOT - 120.0, N_PLOT - 45.5, "EPSG:3997"))
    assert abs(off["x"] - 120.0) < 0.01 and abs(off["y"] - 45.5) < 0.01, off
    # the turn is grid convergence: about (lon - central meridian) * sin(lat); DLTM central meridian 55°20' E
    expect = (LON - (55 + 20 / 60)) * math.sin(math.radians(LAT))
    assert abs(off["rot_deg"] - expect) < 0.005, (off["rot_deg"], expect)
    assert "Placed from the plot's map location" in off["note"]


def test_reasons_when_it_cannot_be_placed():
    assert "no map location" in auto_placement(json.loads(V1), P(E_PLOT, N_PLOT, "EPSG:3997"))["note"]
    r = auto_placement(json.loads(GEO), P(E_PLOT, N_PLOT, "Revit Shared Coordinates"))
    assert r["source"] == "none" and "not a known grid" in r["note"] and "EPSG:3997" in r["note"]
    assert "no origin" in auto_placement(json.loads(GEO), P(None, None, "EPSG:3997"))["note"]
    far = auto_placement(json.loads(GEO), P(E_PLOT - 30000, N_PLOT, "EPSG:3997"))
    assert far["source"] == "map" and "may be wrong" in far["note"]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_SPACIO_DIR", os.getenv("MT_TEST_SPACIO_DIR") or "/nonexistent-spacio")
    db = get_session_factory()()
    try:
        users = {}
        for role in ("editor", "viewer"):
            u = User(username=f"cp_{role}", password_hash=hash_password("CpPassw0rd!"), role=role)
            db.add(u)
            db.commit()
            s = create_user_session(db, u)
            users[role] = {"sid": s.id, "csrf": s.csrf_token}
        p = Project(name="Placement project", origin_easting=E_PLOT - 200.0, origin_northing=N_PLOT + 80.0, origin_crs="EPSG:3997")
        q = Project(name="Unknown grid", origin_easting=481559.6, origin_northing=2761729.4, origin_crs="Revit Shared Coordinates")
        db.add_all([p, q])
        db.commit()
        return {"project": p.id, "unknown": q.id, "users": users}
    finally:
        db.close()


def _c(env, role):
    c = TestClient(app)
    c.cookies.set("session_id", env["users"][role]["sid"])
    return c, {"X-CSRF-Token": env["users"][role]["csrf"]}


def _import(c, h, pid, data):
    return c.post(f"/api/projects/{pid}/concepts", headers=h, files={"file": ("x.concept.json", io.BytesIO(data), "application/json")})


def test_import_places_from_the_map_and_everyone_sees_it(env):
    c, h = _c(env, "editor")
    v = _import(c, h, env["project"], GEO).json()
    pl = v["placement"]
    assert pl["source"] == "map" and abs(pl["x"] - 200.0) < 0.01 and abs(pl["y"] + 80.0) < 0.01, pl
    cv, hv = _c(env, "viewer")
    seen = cv.get(f"/api/projects/{env['project']}/concepts/{v['id']}", headers=hv).json()["placement"]
    assert seen == pl
    if os.getenv("MT_TEST_SPACIO_DIR"):
        assert v["verified"] is True, v["verify_note"]


def test_manual_placement_and_back_to_the_map(env):
    c, h = _c(env, "editor")
    v = _import(c, h, env["project"], GEO).json()
    url = f"/api/projects/{env['project']}/concepts/{v['id']}/placement"
    r = c.post(url, json={"mode": "manual", "x": 12.5, "y": -3, "rot_deg": 370}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["placement"] | {"note": ""} == {"x": 12.5, "y": -3.0, "rot_deg": 10.0, "source": "manual", "note": ""}
    assert c.post(url, json={"mode": "manual", "x": 1, "y": 2}, headers=h).status_code == 400
    assert c.post(url, json={"mode": "manual", "x": 90000, "y": 0, "rot_deg": 0}, headers=h).status_code == 400
    assert c.post(url, json={"mode": "spin"}, headers=h).status_code == 400
    back = c.post(url, json={"mode": "map"}, headers=h).json()["placement"]
    assert back["source"] == "map" and abs(back["x"] - 200.0) < 0.01
    cv, hv = _c(env, "viewer")
    assert cv.post(url, json={"mode": "map"}, headers=hv).status_code == 403
    assert c.post(url, json={"mode": "map"}).status_code == 403, "CSRF token required"


def test_unknown_grid_or_no_map_location_says_why(env):
    c, h = _c(env, "editor")
    v = _import(c, h, env["unknown"], GEO).json()
    assert v["placement"]["source"] == "none" and "not a known grid" in v["placement"]["note"]
    r = c.post(f"/api/projects/{env['unknown']}/concepts/{v['id']}/placement", json={"mode": "map"}, headers=h)
    assert r.status_code == 400 and "EPSG:3997" in r.json()["detail"]
    w = _import(c, h, env["project"], V1).json()
    assert w["placement"]["source"] == "none" and "no map location" in w["placement"]["note"]


def test_admin_names_the_project_grid_then_concepts_can_be_placed(env, monkeypatch):
    db = get_session_factory()()
    try:
        u = User(username="cp_admin", password_hash=hash_password("CpPassw0rd!"), role="admin")
        db.add(u)
        db.commit()
        s = create_user_session(db, u)
        admin = (s.id, s.csrf_token)
        db.get(Project, env["unknown"]).origin_easting, db.get(Project, env["unknown"]).origin_northing = E_PLOT + 10, N_PLOT
        db.commit()
    finally:
        db.close()
    c, h = _c(env, "editor")
    v = _import(c, h, env["unknown"], GEO).json()
    url = f"/api/projects/{env['unknown']}/grid"
    assert c.post(url, json={"crs": "EPSG:3997"}, headers=h).status_code == 403, "editors cannot change the grid"
    a = TestClient(app)
    a.cookies.set("session_id", admin[0])
    ha = {"X-CSRF-Token": admin[1]}
    assert a.post(url, json={"crs": "Revit"}, headers=ha).status_code == 400
    assert a.post(url, json={"crs": "EPSG:27700"}, headers=ha).status_code == 400, "British grid does not cover Dubai"
    r = a.post(url, json={"crs": "3997"}, headers=ha)
    assert r.status_code == 200 and r.json()["crs"] == "EPSG:3997", r.text
    assert c.get(url, headers=h).json()["epsg"] == "EPSG:3997"
    pl = c.post(f"/api/projects/{env['unknown']}/concepts/{v['id']}/placement", json={"mode": "map"}, headers=h).json()["placement"]
    assert pl["source"] == "map" and abs(pl["x"] + 10) < 0.01 and abs(pl["y"]) < 0.01
