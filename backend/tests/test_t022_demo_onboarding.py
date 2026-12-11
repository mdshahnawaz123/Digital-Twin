"""T-022: Hosted demo project + server-side first-run guide onboarding tests.

Checks:
- Single Alembic head e2a3b4c5d6f7 + idempotent upgrade/downgrade roundtrip.
- Demo creation runs once per user, costs zero credits, and contains sample model + issues + clash +
  4D storey dates + BOQ + ISO 19650 status + FM asset with warranty dates + saved walk tour,
  all labelled "Sample project, sample figures".
- Isolated per firm (user A cannot see user B's demo project).
- Deleting the demo project works and does not auto-recreate unless explicitly requested.
- Guide dismissal / step persists on the server per user.
- In-house mode (MT_HOSTED unset) creates nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from app import account_link as al
from app import tours as tours_mod
from app.database import get_engine, get_session_factory
from app.demo_project import DEMO_LABEL
from app.main import app
from app.models import (
    CostRate,
    Element,
    FmAsset,
    Issue,
    ModelFile,
    ProgrammeActivity,
    Project,
    SpatialStructure,
    Unit,
    UserOnboarding,
)

KEY = "k" * 40
ACCOUNTS = {
    "tok-olivia": {"id": "1" * 32, "name": "Olivia Architect", "email": "olivia@example.com"},
    "tok-omar": {"id": "2" * 32, "name": "Omar Developer", "email": "omar@example.com"},
}


@pytest.fixture
def hosted_env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_HOSTED", "1")
    monkeypatch.setenv("MT_PUBLIC_ORIGIN", "https://twin.example.com")
    monkeypatch.setenv("ACCOUNT_URL", "https://account.example.com")
    monkeypatch.setenv("ACCOUNT_SERVICE_KEY", KEY)

    state = {"credits": {"1" * 32: 500, "2" * 32: 500}, "usage": []}

    def fake_post(path, body):
        acct = ACCOUNTS.get(body.get("token"))
        if not acct:
            return 401, {"detail": "not signed in"}
        st = {
            "user": acct,
            "credits": state["credits"][acct["id"]],
            "free_credits": 500,
            "subscription": {"active": False},
            "can_run": state["credits"][acct["id"]] > 0,
        }
        if path == "/internal/session":
            return 200, st
        if path == "/internal/usage":
            state["usage"].append((acct["id"], body["app"], body["action"]))
            if state["credits"][acct["id"]] <= 0:
                return 402, {**st, "message": "Your 500 free credits are used up."}
            state["credits"][acct["id"]] -= 1
            return 200, {**st, "allowed": True, "credits": state["credits"][acct["id"]]}
        return 404, {}

    monkeypatch.setattr(al, "_post", fake_post)
    al._cache.clear()
    yield state
    al._cache.clear()


def _sign_in(token: str):
    c = TestClient(app, follow_redirects=False, base_url="https://testserver")
    c.cookies.set("rea_session", token)
    r = c.get("/api/auth/rea", params={"next": "/"})
    assert r.status_code == 303, r.text
    st = c.get("/api/auth/status").json()
    return c, {"X-CSRF-Token": st["csrf_token"]}


def test_alembic_single_head_and_onboarding_migration():
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected single Alembic head, got {heads}"
    assert any(r.revision == "e2a3b4c5d6f7" for r in script.walk_revisions())

    assert "user_onboarding" in sa.inspect(get_engine()).get_table_names()
    command.stamp(cfg, "d1f2a3b4c5e6")
    command.upgrade(cfg, "e2a3b4c5d6f7")
    assert "user_onboarding" in sa.inspect(get_engine()).get_table_names()

    command.downgrade(cfg, "d1f2a3b4c5e6")
    assert "user_onboarding" not in sa.inspect(get_engine()).get_table_names()

    command.upgrade(cfg, "e2a3b4c5d6f7")
    assert "user_onboarding" in sa.inspect(get_engine()).get_table_names()


def test_demo_created_once_zero_credits_and_complete_sample_features(hosted_env):
    c, h = _sign_in("tok-olivia")

    st0 = c.get("/api/onboarding").json()
    assert st0["hosted"] is True
    assert st0["demo_seeded"] is False
    assert st0["guide_dismissed"] is False

    # First ensure-demo creates the demo project with 0 credits charged
    r1 = c.post("/api/onboarding/ensure-demo", json={}, headers=h)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["created"] is True
    pid = d1["project_id"]
    assert pid is not None
    assert DEMO_LABEL in d1["project_name"]
    assert hosted_env["usage"] == []
    assert hosted_env["credits"]["1" * 32] == 500

    # Second ensure-demo is a no-op (runs once per user)
    r2 = c.post("/api/onboarding/ensure-demo", json={}, headers=h)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["created"] is False
    assert d2["project_id"] == pid
    assert hosted_env["usage"] == []

    # Verify all required demo content is present and clearly labelled
    db = get_session_factory()()
    try:
        proj = db.get(Project, pid)
        assert proj is not None and DEMO_LABEL in proj.name and DEMO_LABEL in (proj.description or "")

        models = db.query(ModelFile).filter(ModelFile.project_id == pid).order_by(ModelFile.id).all()
        assert len(models) == 2  # the Duplex Apartment architecture and MEP models (real Revit exports)
        assert all(m.status == "ready" and m.info_status == "S2" and m.element_count > 0 for m in models)
        assert [m.filename for m in models] == ["Duplex_A_20110907_Architecture.ifc", "Duplex_MEP_20110907.ifc"]
        assert "buildingSMART" in proj.description and "CC BY 4.0" in proj.description  # licence attribution

        issues = db.query(Issue).filter(Issue.project_id == pid).all()
        assert len(issues) >= 3
        assert any(i.topic_type == "Clash" for i in issues)
        assert all(i.viewpoint_data and DEMO_LABEL in i.title for i in issues)
        # every clash links one real MEP element and one real architecture element
        arch_id, mep_id = models[0].id, models[1].id
        clashes = [i for i in issues if i.topic_type == "Clash"]
        for i in clashes:
            linked = json.loads(i.linked_elements)
            assert {e["model_id"] for e in linked} == {arch_id, mep_id}, i.title
        assert all(i.linked_elements for i in issues)

        # the unit register holds the two homes, each made of its ten rooms from the architecture model
        units = {u.unit_key: u for u in db.query(Unit).filter(Unit.project_id == pid)}
        assert set(units) == {"Home A", "Home B"}
        for u in units.values():
            assert u.model_id == arch_id and len(json.loads(u.member_element_guids)) == 10
            assert 100 < u.internal_area < 200
        acts = db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == pid).all()
        assert len(acts) == 4
        storeys = {s.name for s in db.query(SpatialStructure).filter(SpatialStructure.model_id == arch_id,
                                                                    SpatialStructure.kind == "storey")}
        assert {a.level for a in acts} <= storeys  # 4D dates sit on the model's own storeys
        assert all(DEMO_LABEL in a.name for a in acts)

        rates = db.query(CostRate).filter(CostRate.project_id == pid).all()
        assert len(rates) >= 2
        assert all(DEMO_LABEL in r.description for r in rates)

        assets = db.query(FmAsset).filter(FmAsset.project_id == pid).all()
        assert len(assets) == 1
        assert db.query(Element).filter(Element.model_id == mep_id, Element.global_id == assets[0].global_id).count() == 1
        assert assets[0].warranty_start is not None and assets[0].warranty_end is not None
        assert DEMO_LABEL in assets[0].notes
    finally:
        db.close()

    tours = tours_mod.list_tours(pid)
    assert len(tours) == 1
    assert DEMO_LABEL in tours[0]["name"]
    assert tours[0]["points"] == 3 and tours[0]["length_m"] > 3  # foyer, living room, kitchen of home A

    # BOQ export from demo works and charges exactly 1 credit
    boq_res = c.get(f"/api/projects/{pid}/boq.xlsx")
    assert boq_res.status_code == 200
    assert len(boq_res.content) > 100
    assert hosted_env["credits"]["1" * 32] == 499


def test_demo_isolated_per_firm_and_deletable(hosted_env):
    ca, ha = _sign_in("tok-olivia")
    cb, hb = _sign_in("tok-omar")

    pid_a = ca.post("/api/onboarding/ensure-demo", json={}, headers=ha).json()["project_id"]
    pid_b = cb.post("/api/onboarding/ensure-demo", json={}, headers=hb).json()["project_id"]
    assert pid_a != pid_b

    # Firm isolation: Omar cannot see Olivia's demo project
    assert cb.get(f"/api/projects/{pid_a}").status_code == 404
    assert all(p["id"] != pid_a for p in cb.get("/api/projects").json())
    assert ca.get(f"/api/projects/{pid_b}").status_code == 404

    # Deleting the demo works and does NOT auto-recreate on normal ensure-demo
    del_r = cb.delete(f"/api/projects/{pid_b}", headers=hb)
    assert del_r.status_code == 200, del_r.text
    assert cb.get(f"/api/projects/{pid_b}").status_code == 404

    again = cb.post("/api/onboarding/ensure-demo", json={}, headers=hb).json()
    assert again["created"] is False
    assert again["project_id"] is None

    # Creating a real project after deleting the demo must not be mistaken for the demo
    real_r = cb.post("/api/projects", json={"name": "Omar Real Project"}, headers=hb)
    assert real_r.status_code == 201
    still_no_demo = cb.post("/api/onboarding/ensure-demo", json={}, headers=hb).json()
    assert still_no_demo["created"] is False
    assert still_no_demo["project_id"] is None

    # Explicit recreate=True (e.g. "Open the demo project" button in empty state) works
    recreated = cb.post("/api/onboarding/ensure-demo", json={"recreate": True}, headers=hb).json()
    assert recreated["created"] is True
    assert recreated["project_id"] is not None and recreated["project_id"] != real_r.json()["id"]
    assert cb.get(f"/api/projects/{recreated['project_id']}").status_code == 200


def test_outdated_demo_upgraded_and_old_project_kept(hosted_env):
    ca, ha = _sign_in("tok-olivia")
    pid_new = ca.post("/api/onboarding/ensure-demo", json={}, headers=ha).json()["project_id"]
    assert ca.get("/api/onboarding").json()["demo_outdated"] is False
    # turn this account's demo into an old-style one (the generated "Demo Residence" made before the Duplex)
    db = get_session_factory()()
    try:
        old = db.get(Project, pid_new)
        old.name = "Demo Residence (Sample project, sample figures)"
        db.commit()
    finally:
        db.close()
    assert ca.get("/api/onboarding").json()["demo_outdated"] is True
    # a plain ensure keeps the old one; upgrade makes the current demo and leaves the old project alone
    assert ca.post("/api/onboarding/ensure-demo", json={}, headers=ha).json()["project_id"] == pid_new
    up = ca.post("/api/onboarding/ensure-demo", json={"upgrade": True}, headers=ha).json()
    assert up["created"] is True and up["project_id"] != pid_new and up["project_name"].startswith("Duplex Apartment")
    assert ca.get(f"/api/projects/{pid_new}").status_code == 200
    st = ca.get("/api/onboarding").json()
    assert st["demo_project_id"] == up["project_id"] and st["demo_outdated"] is False
    # upgrading again does nothing
    assert ca.post("/api/onboarding/ensure-demo", json={"upgrade": True}, headers=ha).json()["created"] is False


def test_guide_state_persisted_on_server_per_user(hosted_env):
    ca, ha = _sign_in("tok-olivia")
    cb, _ = _sign_in("tok-omar")

    r = ca.post("/api/onboarding/guide", json={"guide_dismissed": True, "guide_step": 4}, headers=ha)
    assert r.status_code == 200
    assert r.json()["guide_dismissed"] is True
    assert r.json()["guide_step"] == 4

    # Persists on reload for Olivia, does not affect Omar
    st_a = ca.get("/api/onboarding").json()
    assert st_a["guide_dismissed"] is True and st_a["guide_step"] == 4
    st_b = cb.get("/api/onboarding").json()
    assert st_b["guide_dismissed"] is False and st_b["guide_step"] == 0


def test_inhouse_mode_creates_nothing(monkeypatch):
    monkeypatch.delenv("MT_HOSTED", raising=False)
    monkeypatch.delenv("MT_AUTH_ENABLED", raising=False)

    c = TestClient(app)
    before_count = len(c.get("/api/projects").json())
    st = c.get("/api/onboarding").json()
    assert st["hosted"] is False
    assert st["demo_seeded"] is False
    assert st["guide_dismissed"] is True

    r = c.post("/api/onboarding/ensure-demo", json={})
    assert r.status_code == 404
    assert len(c.get("/api/projects").json()) == before_count
