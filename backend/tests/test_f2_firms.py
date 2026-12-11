"""Platform F2: firms (tenants). With sign-in on, a user of firm A can never read, change or even probe the
projects, models, issues, viewpoints or users of firm B: every API route answers 404 for firm B's ids.
The route list comes from the app itself (shared with the role matrix), so a new route is covered automatically."""
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Issue, ModelFile, Organisation, Project, User, Viewpoint
from app.sample_generator import generate_all_samples
from app.tenancy import DEFAULT_FIRM, ensure_default_firm
from app.worker import process_model_job
from tests.test_role_matrix import ROLE_MATRIX, _collect_app_routes

GUARDED = ("{project_id}", "{model_id}", "{issue_id}", "{viewpoint_id}", "{user_id}")


@pytest.fixture
def two_firms(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        env = {}
        for key in ("A", "B"):
            org = Organisation(name=f"Firm {key}")
            db.add(org)
            db.commit()
            users = {}
            for role in ("admin", "editor", "viewer"):
                u = User(username=f"f2_{key}_{role}", password_hash=hash_password("F2-Passw0rd!"), role=role, org_id=org.id)
                db.add(u)
                db.commit()
                s = create_user_session(db, u)
                users[role] = {"id": u.id, "sid": s.id, "csrf": s.csrf_token}
            p = Project(name=f"Firm {key} project", org_id=org.id)
            db.add(p)
            db.commit()
            fp = Path(samples[key]["filepath"])
            m = ModelFile(project_id=p.id, name=key, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"f2_{key}", status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
            i = Issue(guid=uuid.uuid4().hex, project_id=p.id, title=f"Issue {key}")
            v = Viewpoint(project_id=p.id, name=f"View {key}", camera_position='{"x":0,"y":0,"z":0}', camera_target='{"x":1,"y":0,"z":0}')
            db.add_all([i, v])
            db.commit()
            env[key] = {"org": org.id, "project": p.id, "model": m.id, "issue": i.id, "viewpoint": v.id, "users": users}
        return env
    finally:
        db.close()


def _client(u):
    c = TestClient(app)
    c.cookies.set("session_id", u["sid"])
    return c, {"X-CSRF-Token": u["csrf"]}


def _call(c, method, path, headers, **kw):
    return getattr(c, method.lower())(path, headers=headers, **({"json": {}} if method in ("POST", "PUT", "PATCH") else {}), **kw)


def _fill(path, ids):
    return (path.replace("{project_id}", str(ids["project"])).replace("{model_id}", str(ids["model"]))
            .replace("{issue_id}", str(ids["issue"])).replace("{viewpoint_id}", str(ids["viewpoint"]))
            .replace("{user_id}", str(ids["user"])).replace("{unit_key}", "x").replace("{global_id}", "x")
            .replace("{tour_id}", "0" * 32))


def test_every_route_hides_another_firms_objects(two_firms):
    """Firm A's admin (the strongest role) calls every route with firm B's ids: always 404, and nothing changes."""
    a, b = two_firms["A"], two_firms["B"]
    b_ids = {**b, "user": b["users"]["viewer"]["id"]}
    c, h = _client(a["users"]["admin"])
    checked = []
    for method, path in _collect_app_routes():
        if not any(p in path for p in GUARDED):
            continue
        r = _call(c, method, _fill(path, b_ids), h)
        assert r.status_code == 404, f"{method} {path} with firm B ids gave {r.status_code}: {r.text[:200]}"
        checked.append((method, path))
    assert len(checked) >= 80, len(checked)
    # nothing of firm B was deleted or changed by those calls
    db = get_session_factory()()
    try:
        assert db.get(Project, b["project"]) and db.get(ModelFile, b["model"]) and db.get(Issue, b["issue"])
        assert db.get(Viewpoint, b["viewpoint"]) and db.get(User, b["users"]["viewer"]["id"]).role == "viewer"
    finally:
        db.close()


def test_own_firm_still_works(two_firms):
    a = two_firms["A"]
    c, h = _client(a["users"]["viewer"])
    assert c.get(f"/api/projects/{a['project']}", headers=h).status_code == 200
    assert c.get(f"/api/models/{a['model']}", headers=h).status_code == 200
    assert c.get(f"/api/projects/{a['project']}/issues", headers=h).status_code == 200


def test_query_and_form_ids_are_checked_too(two_firms):
    a, b = two_firms["A"], two_firms["B"]
    c, h = _client(a["users"]["admin"])
    r = c.get("/api/models/compare", params={"base_model_id": a["model"], "target_model_id": b["model"]}, headers=h)
    assert r.status_code == 404
    r = c.get(f"/api/projects/{a['project']}/checks", params={"model_id": b["model"]}, headers=h)
    assert r.status_code == 404
    r = c.post("/api/models/upload", data={"project_id": str(b["project"])},
               files={"file": ("x.ifc", b"ISO-10303-21;", "application/octet-stream")}, headers=h)
    assert r.status_code == 404
    r = c.post("/api/models/upload", data={"project_id": str(a["project"]), "parent_model_id": str(b["model"])},
               files={"file": ("x.ifc", b"ISO-10303-21;", "application/octet-stream")}, headers=h)
    assert r.status_code == 404
    r = c.post(f"/api/projects/{a['project']}/live-import", data={"key_col": "k", "model_id": str(b["model"])},
               files={"file": ("x.csv", b"k\n1\n", "text/csv")}, headers=h)
    assert r.status_code == 404


def test_lists_and_new_objects_stay_in_the_callers_firm(two_firms):
    a, b = two_firms["A"], two_firms["B"]
    c, h = _client(a["users"]["admin"])
    ids = {p["id"] for p in c.get("/api/projects", headers=h).json()}
    assert a["project"] in ids and b["project"] not in ids
    users = {u["username"] for u in c.get("/api/users", headers=h).json()}
    assert users == {"f2_A_admin", "f2_A_editor", "f2_A_viewer"}
    new_p = c.post("/api/projects", json={"name": "New A"}, headers=h).json()
    new_u = c.post("/api/users", json={"username": "f2_A_new", "password": "F2-Passw0rd!", "role": "viewer"}, headers=h)
    assert new_u.status_code == 201
    db = get_session_factory()()
    try:
        assert db.get(Project, new_p["id"]).org_id == a["org"]
        assert db.query(User).filter(User.username == "f2_A_new").one().org_id == a["org"]
    finally:
        db.close()
    cb, hb = _client(b["users"]["admin"])
    assert new_p["id"] not in {p["id"] for p in cb.get("/api/projects", headers=hb).json()}


def test_existing_projects_and_users_go_to_the_default_firm():
    """Upgrade of an existing install: projects and users without a firm land in the default firm."""
    db = get_session_factory()()
    try:
        p = Project(name="Old project")
        u = User(username="old_user", password_hash=hash_password("x"), role="editor")
        db.add_all([p, u])
        db.commit()
        org = ensure_default_firm(db)
        assert org.name == DEFAULT_FIRM
        db.refresh(p)
        db.refresh(u)
        assert p.org_id == org.id and u.org_id == org.id
        assert ensure_default_firm(db).id == org.id  # idempotent
    finally:
        db.close()


def test_sign_in_off_sees_everything(two_firms, monkeypatch):
    """The single-user in-house install (sign-in off) is unchanged: every project is listed."""
    monkeypatch.setenv("MT_AUTH_ENABLED", "false")
    ids = {p["id"] for p in TestClient(app).get("/api/projects").json()}
    assert {two_firms["A"]["project"], two_firms["B"]["project"]} <= ids


def test_bridge_lists_stay_in_the_callers_firm(two_firms):
    """The read-only model bridge lists (models, review markups) take no id in the path, so the router guard cannot
    see which project they read: they must filter to the caller's firm (and guest projects) themselves."""
    a, b = two_firms["A"], two_firms["B"]
    db = get_session_factory()()
    try:
        for key in ("A", "B"):
            db.add(Issue(guid=uuid.uuid4().hex, project_id=two_firms[key]["project"], title=f"Markup {key}",
                         markup_json='{"schema": "mt-markup/1.0", "shapes": []}'))
        db.commit()
    finally:
        db.close()
    c, h = _client(a["users"]["viewer"])
    models = c.get("/api/bridge/models", headers=h).json()
    assert {m["project_id"] for m in models} == {a["project"]}
    assert c.get(f"/api/bridge/models?project_id={b['project']}", headers=h).json() == []
    markups = c.get("/api/bridge/markups", headers=h).json()
    assert {m["title"] for m in markups} == {"Markup A"}
    assert c.get(f"/api/bridge/markups?project_id={b['project']}", headers=h).json() == []
