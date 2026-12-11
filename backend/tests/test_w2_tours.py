"""W2: guided walk tours - validation, storage as JSON files (not the database), roles."""
import math

import pytest

from app.database import get_session_factory
from app.models import Project


@pytest.fixture
def project():
    db = get_session_factory()()
    try:
        p = Project(name="W2 project")
        db.add(p)
        db.commit()
        return p.id
    finally:
        db.close()


def _pts(n=10):
    return [{"x": i * 0.3, "y": 1.7, "z": 0.0, "yaw": 0.1 * i, "pitch": 0.0, "t": i * 0.2} for i in range(n)]


def test_validation_rejects_bad_tours():
    from app.tours import TourError, validate

    ok = validate({"name": "  Lobby <b>walk</b> ", "points": _pts()})
    assert ok["name"] == "Lobby bwalk/b" and len(ok["points"]) == 10
    bad = [
        {"name": "", "points": _pts()},
        {"name": "x" * 81, "points": _pts()},
        {"name": "a", "points": _pts(1)},
        {"name": "a", "points": _pts(5001)},
        {"name": "a", "points": _pts()[:3] + [{"x": math.nan, "y": 0, "z": 0, "yaw": 0, "pitch": 0, "t": 9}]},
        {"name": "a", "points": _pts()[:3] + [{"x": "1", "y": 0, "z": 0, "yaw": 0, "pitch": 0, "t": 9}]},
        {"name": "a", "points": _pts()[:3] + [{"x": 0, "y": 0, "z": 0, "yaw": 0, "pitch": 3, "t": 9}]},
        {"name": "a", "points": [_pts()[3], _pts()[1]]},  # time goes backwards
        {"name": "a", "points": "nope"},
    ]
    for b in bad:
        with pytest.raises(TourError):
            validate(b)


def test_saved_as_json_files_and_ids_are_checked(project):
    from app import tours
    from app.config import settings

    s = tours.save(project, {"name": "Sky garden", "points": _pts()}, "ed")
    assert s["points"] == 10 and s["duration_s"] == pytest.approx(1.8) and s["length_m"] == pytest.approx(2.7)
    # Platform F3: stored in the firm's storage (local backend: <data>/store/firms/<firm>/projects/<id>/tours/)
    assert list((settings.data_dir / "store" / "firms").glob(f"*/projects/{project}/tours/{s['id']}.json"))
    assert [t["id"] for t in tours.list_tours(project)] == [s["id"]]
    assert tours.get(project, s["id"])["points"][3]["x"] == pytest.approx(0.9)
    for bad in ("../../db/masterplan", "abc", s["id"].upper()):
        with pytest.raises(tours.TourError):
            tours.get(project, bad)
    tours.delete(project, s["id"])
    assert tours.list_tours(project) == []


def test_api_viewers_play_editors_record(project, monkeypatch):
    from fastapi.testclient import TestClient

    from app.auth import create_user_session, hash_password
    from app.main import app
    from app.models import User

    c = TestClient(app)
    r = c.post(f"/api/projects/{project}/tours", json={"name": "Lobby to roof", "points": _pts(20)})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert c.post(f"/api/projects/{project}/tours", json={"name": "", "points": _pts()}).status_code == 400
    assert c.get(f"/api/projects/{project}/tours/{'0' * 32}").status_code == 404
    assert c.get(f"/api/projects/{project}/tours/not-an-id").status_code == 400
    assert c.get("/api/projects/999999/tours").status_code == 404
    assert c.get(f"/api/projects/{project}/tours").json()["tours"][0]["name"] == "Lobby to roof"

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="w2_viewer", password_hash=hash_password("Passw0rd!x"), role="viewer")
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
        token = sess.csrf_token
    finally:
        db.close()
    v = TestClient(app)
    v.cookies.set("session_id", sess.id)
    assert v.get(f"/api/projects/{project}/tours").status_code == 200
    assert len(v.get(f"/api/projects/{project}/tours/{tid}").json()["points"]) == 20
    h = {"X-CSRF-Token": token}
    assert v.post(f"/api/projects/{project}/tours", json={"name": "x", "points": _pts()}, headers=h).status_code == 403
    assert v.delete(f"/api/projects/{project}/tours/{tid}", headers=h).status_code == 403
    assert TestClient(app).get(f"/api/projects/{project}/tours").status_code == 401  # signed out

    monkeypatch.setenv("MT_AUTH_ENABLED", "false")
    assert c.delete(f"/api/projects/{project}/tours/{tid}").status_code == 204
    assert c.delete(f"/api/projects/{project}/tours/{tid}").status_code == 404
