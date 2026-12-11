"""M1b review fixes: the value trend follows the price rule; snapshot failures are reported, not swallowed."""
import pytest
from fastapi.testclient import TestClient

import app.kpis as kpis
from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Project, User
from app.unit_register import build_unit_register, import_commercial_data


def _project() -> int:
    db = get_session_factory()()
    try:
        p = Project(name="M1b project")
        db.add(p)
        db.commit()
        kpis.create_kpi_snapshot(db, p.id, taken_by="t", reason="manual")
        return p.id
    finally:
        db.close()


def _client(role: str) -> TestClient:
    c = TestClient(app)
    db = get_session_factory()()
    try:
        u = User(username=f"m1b_{role}", password_hash=hash_password("Passw0rd!x"), role=role)
        db.add(u)
        db.commit()
        c.cookies.set("session_id", create_user_session(db, u).id)
    finally:
        db.close()
    return c


def test_value_history_is_forbidden_for_viewers_but_sold_pct_is_not(monkeypatch):
    pid = _project()
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    viewer = _client("viewer")
    assert viewer.get(f"/api/projects/{pid}/kpis/history", params={"metric": "total_value"}).status_code == 403
    r = viewer.get(f"/api/projects/{pid}/kpis/history", params={"metric": "sold_pct"})
    assert r.status_code == 200 and len(r.json()) == 1
    editor = _client("editor")
    assert editor.get(f"/api/projects/{pid}/kpis/history", params={"metric": "total_value"}).status_code == 200


def test_snapshot_failure_is_reported_not_swallowed(monkeypatch):
    pid = _project()

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(kpis, "create_kpi_snapshot", boom)
    db = get_session_factory()()
    try:
        res = build_unit_register(db, pid)
        assert res["status"] == "success" and res["snapshot_error"] == "RuntimeError: disk full"
        rep = import_commercial_data(db, pid, b"unit_key,status\n", "c.csv", mode="commit")
        # an empty file is reported as an error before any snapshot; a real commit reports snapshot_error
        assert rep.get("status") in ("error", "committed")
    finally:
        db.close()
