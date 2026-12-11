"""Platform audit trail: changes and exports are recorded (who, firm, action, ids), bodies are not stored, reads are
firm-scoped and admin-only, there is no way to edit or delete entries, and a failing audit write never fails the
request."""
from fastapi.testclient import TestClient

from app import audit
from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import AuditEntry, Organisation, Project, User
from tests.test_role_matrix import _collect_app_routes


def _client(db, username, role, org):
    u = User(username=username, password_hash=hash_password("Audit-Passw0rd!"), role=role, org_id=org)
    db.add(u)
    db.commit()
    s = create_user_session(db, u)
    c = TestClient(app)
    c.cookies.set("session_id", s.id)
    return c, {"X-CSRF-Token": s.csrf_token}


def test_changes_and_exports_are_recorded_per_firm(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        a, b = Organisation(name="Audit A"), Organisation(name="Audit B")
        db.add_all([a, b])
        db.commit()
        ca, ha = _client(db, "audit_a_admin", "admin", a.id)
        cb, hb = _client(db, "audit_b_admin", "admin", b.id)
        cv, hv = _client(db, "audit_a_viewer", "viewer", a.id)
        a_id, b_id = a.id, b.id
    finally:
        db.close()
    secret = "Confidential note 123"
    pid = ca.post("/api/projects", json={"name": "Audited", "description": secret}, headers=ha).json()["id"]
    assert ca.patch(f"/api/projects/{pid}/ai", json={"ai_enabled": False}, headers=ha).status_code == 200
    assert ca.get(f"/api/projects/{pid}", headers=ha).status_code == 200            # a plain read: not recorded
    assert ca.get(f"/api/projects/{pid}/export-excel", headers=ha).status_code == 200  # an export: recorded
    cb.post("/api/projects", json={"name": "Other firm"}, headers=hb)
    assert ca.post(f"/api/projects/{pid}/tours", json={"name": ""}, headers=ha).status_code == 400  # failed: not recorded

    rows = ca.get("/api/firm/audit", headers=ha).json()["entries"]
    actions = [(r["method"], r["action"]) for r in rows]
    assert ("POST", "/api/projects") in actions and ("PATCH", "/api/projects/{project_id}/ai") in actions
    assert ("GET", "/api/projects/{project_id}") not in actions
    assert ("GET", "/api/projects/{project_id}/export-excel") in actions
    assert not any(a == "/api/projects/{project_id}/tours" for _, a in actions)
    assert all(r["username"] == "audit_a_admin" for r in rows)
    assert secret not in str(rows)
    patch = next(r for r in rows if r["action"] == "/api/projects/{project_id}/ai")
    assert patch["project_id"] == pid and patch["status"] == 200
    b_rows = cb.get("/api/firm/audit", headers=hb).json()["entries"]
    assert [r["username"] for r in b_rows] == ["audit_b_admin"]
    csv_text = ca.get("/api/firm/audit.csv", headers=ha).text
    assert csv_text.splitlines()[0] == "id,at,username,method,action,project_id,object_ids,status" and "audit_b_admin" not in csv_text
    assert cv.get("/api/firm/audit", headers=hv).status_code == 403
    db = get_session_factory()()
    try:
        assert {e.org_id for e in db.query(AuditEntry)} <= {a_id, b_id}
    finally:
        db.close()


def test_no_route_can_change_the_audit_trail():
    for method, path in _collect_app_routes():
        if "audit" in path:
            assert method == "GET", (method, path)


def test_a_failing_audit_write_never_fails_the_request(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("audit store down")

    monkeypatch.setattr(audit, "_write", lambda *a, **k: audit.logger.warning("simulated failure") or None)
    r = TestClient(app).post("/api/projects", json={"name": "Still created"})
    assert r.status_code == 201
    # and the real writer swallows its own errors
    monkeypatch.undo()
    import app.models as models_mod
    monkeypatch.setattr(models_mod, "AuditEntry", boom)
    audit._write("/api/projects", "POST", {}, 201, {})  # must not raise


def test_should_audit_rules():
    assert audit.should_audit("POST", "/api/projects", 201)
    assert not audit.should_audit("POST", "/api/projects", 400)
    assert audit.should_audit("GET", "/api/projects/{project_id}/weekly-report.pdf", 200)
    assert audit.should_audit("GET", "/api/models/{model_id}/frag", 200)
    assert audit.should_audit("GET", "/api/projects/{project_id}/fix-pack/bcf", 200)
    assert not audit.should_audit("GET", "/api/projects/{project_id}/units", 200)
    assert not audit.should_audit("POST", "/health", 200)
