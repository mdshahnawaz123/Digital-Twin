"""Change drift: the live models against the approved concept (2026-11-09)."""
import io
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.drift import norm
from app.main import app
from app.models import ModelFile, Project, SpatialStructure, Unit, User

FIX = Path(__file__).parent / "fixtures" / "concepts"
V1 = (FIX / "tower_v1.concept.json").read_bytes()  # Tower A (tag B1): 18 storeys, 180 homes
TOWER = json.loads(V1)["outputs"]["buildings"][0]
BASES = [s["base"] for s in TOWER["storeys"]]
UNITS = TOWER["unit_list"]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_SPACIO_DIR", os.getenv("MT_TEST_SPACIO_DIR") or "/nonexistent-spacio")
    db = get_session_factory()()
    try:
        users = {}
        for role in ("admin", "editor", "viewer"):
            u = User(username=f"df_{role}", password_hash=hash_password("DfPassw0rd!"), role=role)
            db.add(u)
            db.commit()
            s = create_user_session(db, u)
            users[role] = {"sid": s.id, "csrf": s.csrf_token}
        p = Project(name="Drift project")
        db.add(p)
        db.commit()
        return {"project": p.id, "users": users}
    finally:
        db.close()


def _c(env, role):
    c = TestClient(app)
    c.cookies.set("session_id", env["users"][role]["sid"])
    return c, {"X-CSRF-Token": env["users"][role]["csrf"]}


def _approve(env):
    c, h = _c(env, "editor")
    pid = env["project"]
    v = c.post(f"/api/projects/{pid}/concepts", headers=h, files={"file": ("x.json", io.BytesIO(V1), "application/json")}).json()
    v2 = c.post(f"/api/projects/{pid}/concepts", headers=h, files={"file": ("y.json", io.BytesIO((FIX / "tower_v2.concept.json").read_bytes()), "application/json")}).json()
    d = c.post(f"/api/projects/{pid}/decisions", json={"title": "Tower A", "concept_ids": [v["id"], v2["id"]]}, headers=h).json()
    ca, ha = _c(env, "admin")
    assert ca.post(f"/api/projects/{pid}/decisions/{d['id']}/decide", json={"concept_id": v["id"], "reason": "Keep all 180 homes"}, headers=ha).status_code == 200
    return c, h, pid


def _live(pid, homes=180, unit_building="Tower-A", level_building="TOWER A", extra_floors=0, nia_scale=1.0):
    db = get_session_factory()()
    try:
        m = ModelFile(project_id=pid, name="ARC", filename="arc.ifc", ifc_path="x.ifc", sha256="0" * 64, status="ready")
        db.add(m)
        db.commit()
        db.add(SpatialStructure(model_id=m.id, global_id="B" * 22, kind="building", name=level_building))
        bases = BASES + [BASES[-1] + 3.2 * (i + 1) for i in range(extra_floors)]
        for i, z in enumerate([-3.5] + bases):  # one basement, left out as below ground
            db.add(SpatialStructure(model_id=m.id, global_id=f"S{i:021d}", kind="storey", name=f"L{i}", elevation=z, parent_global_id="B" * 22))
        for i, u in enumerate(UNITS[:homes]):
            db.add(Unit(project_id=pid, unit_key=f"A-{i:04d}", sort_key=f"{i:06d}", building=unit_building, storey=str(u["floor"]),
                        unit_type=u["type"], internal_area=u["nia"] * nia_scale, total_area=u["nia"], key_source="model-explicit"))
        db.commit()
    finally:
        db.close()


def test_names_are_tidied_for_pairing():
    assert norm("Tower-A") == norm("TOWER A") == norm("tower a") == "towera"
    assert norm("Building B1") == norm("b1")


def test_no_approved_concept_says_so(env):
    c, h = _c(env, "viewer")
    r = c.get(f"/api/projects/{env['project']}/drift", headers=h).json()
    assert r["status"] == "no_approved" and "Decision Room" in r["note"]


def test_live_matches_the_approved_concept(env):
    c, h, pid = _approve(env)
    _live(pid)
    r = c.get(f"/api/projects/{pid}/drift", headers=h).json()
    assert r["approved"]["label"] == "v1 · Option B"
    b = r["buildings"][0]
    assert b["units_building"] == "Tower-A" and b["levels_building"] == "TOWER A" and b["units_how"] == "name"
    m = {x["key"]: x for x in b["metrics"]}
    assert m["homes"]["live"] == 180 and m["storeys"]["live"] == 18, m
    assert abs(m["top_level"]["live"] - m["top_level"]["approved"]) < 0.01
    assert r["status"] == "same" and r["drift_count"] == 0, r


def test_two_more_floors_and_fewer_homes_are_flagged(env):
    c, h, pid = _approve(env)
    _live(pid, homes=176, extra_floors=2, nia_scale=0.95)
    r = c.get(f"/api/projects/{pid}/drift", headers=h).json()
    m = {x["key"]: x for x in r["buildings"][0]["metrics"]}
    assert m["storeys"]["status"] == "drift" and m["storeys"]["delta"] == 2
    assert m["top_level"]["status"] == "drift" and abs(m["top_level"]["delta"] - 6.4) < 0.01
    assert m["homes"]["status"] == "drift" and m["homes"]["delta"] == -4
    assert m["nia"]["status"] == "drift"
    assert r["status"] == "drift" and r["drift_count"] == 4


def test_unmatched_names_are_paired_by_an_editor(env):
    c, h, pid = _approve(env)
    _live(pid, unit_building="T5", level_building="Plot 12 Tower")
    r = c.get(f"/api/projects/{pid}/drift", headers=h).json()
    assert r["status"] == "incomplete" and r["buildings"][0]["units_building"] is None
    assert r["live_unit_buildings"] == ["T5"] and r["live_level_buildings"] == ["Plot 12 Tower"]
    cb = r["buildings"][0]["concept"]["id"]
    cv, hv = _c(env, "viewer")
    assert cv.post(f"/api/projects/{pid}/drift/pair", json={"concept_building": cb, "units_building": "T5"}, headers=hv).status_code == 403
    assert c.post(f"/api/projects/{pid}/drift/pair", json={"concept_building": cb, "units_building": "Nope"}, headers=h).status_code == 400
    assert c.post(f"/api/projects/{pid}/drift/pair", json={"concept_building": "ghost", "units_building": "T5"}, headers=h).status_code == 404
    assert c.post(f"/api/projects/{pid}/drift/pair", json={"concept_building": cb, "units_building": "T5", "levels_building": "Plot 12 Tower"}, headers=h).status_code == 200
    r = c.get(f"/api/projects/{pid}/drift", headers=h).json()
    b = r["buildings"][0]
    assert b["units_how"] == "editor" and b["levels_how"] == "editor" and r["status"] == "same"
    # un-pair the levels again: back to incomplete
    c.post(f"/api/projects/{pid}/drift/pair", json={"concept_building": cb, "levels_building": ""}, headers=h)
    assert c.get(f"/api/projects/{pid}/drift", headers=h).json()["status"] == "incomplete"
