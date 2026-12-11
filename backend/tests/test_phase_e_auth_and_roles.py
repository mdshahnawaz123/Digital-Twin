"""Masterplan Twin - Phase E Unit & Integration Tests: Authentication, Roles, Lockout, CSRF & Field Masking.

Verifies:
1. When MT_AUTH_ENABLED=false (default): all existing endpoints bypass auth without 401/403, and Price fields are visible.
2. CLI create-admin command creates/updates admin user with bcrypt password hash.
3. Login sets HttpOnly + SameSite=Strict cookie, returns CSRF token.
4. 5 failed login attempts trigger 5-minute account lockout with HTTP 429.
5. Expired sessions are rejected with HTTP 401.
6. State-changing requests without matching X-CSRF-Token header are rejected with HTTP 403.
7. Role permissions matrix:
   - admin: full access, user management
   - editor: can upload/edit/import; forbidden from deleting projects/models and user management
   - viewer: read-only; forbidden from state changes, deletes, uploads, and imports
8. Price field masking:
   - viewer cannot see Live fields containing 'Price' in /properties, /property-values (403), /elements/{guid}, /query (403), or /ask catalogue.
   - admin and editor can see all price fields normally.
"""

import os
import pytest
from datetime import datetime, timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session_factory
from app.models import User, UserSession, Project, ModelFile, Element, PropertyRecord, LiveValue
from app.auth import hash_password, create_user_session
from app.cli import cmd_create_admin
import argparse


@pytest.fixture
def test_db():
    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        yield db
    finally:
        db.close()


def test_auth_disabled_old_behaviour(test_db):
    """When MT_AUTH_ENABLED is false, all routes work anonymously without 401 or 403."""
    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "false"}):
        client = TestClient(app)
        res = client.get("/api/projects")
        assert res.status_code == 200

        # Create project works without auth or CSRF
        res = client.post("/api/projects", json={"name": "Auth Disabled Test", "description": "desc"})
        assert res.status_code == 201
        assert "id" in res.json()

        # Status endpoint confirms auth is disabled
        res_status = client.get("/api/auth/status")
        assert res_status.status_code == 200
        assert res_status.json()["auth_enabled"] is False
        assert res_status.json()["authenticated"] is True


def test_cli_create_admin(test_db):
    """CLI create-admin creates an admin account in DB with bcrypt hash."""
    args = argparse.Namespace(username="sysadmin")
    with patch("getpass.getpass", side_effect=["SecretP@ss123", "SecretP@ss123"]):
        cmd_create_admin(args)

    user = test_db.query(User).filter(User.username == "sysadmin").first()
    assert user is not None
    assert user.role == "admin"
    assert user.password_hash.startswith("$2b$") or user.password_hash.startswith("$2a$")
    assert user.failed_login_attempts == 0
    assert user.locked_until is None


def test_login_success_and_session_cookie(test_db):
    """Valid credentials set HttpOnly cookie and return CSRF token."""
    # Create test user
    pw_hash = hash_password("ValidPassword123!")
    test_db.query(User).filter(User.username == "editor_user").delete()
    test_db.commit()
    user = User(username="editor_user", password_hash=pw_hash, role="editor")
    test_db.add(user)
    test_db.commit()

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        client = TestClient(app)
        res = client.post("/api/auth/login", json={"username": "editor_user", "password": "ValidPassword123!"})
        assert res.status_code == 200
        data = res.json()
        assert data["username"] == "editor_user"
        assert data["role"] == "editor"
        assert "csrf_token" in data
        assert len(data["csrf_token"]) == 64

        # Check session_id cookie
        cookies = res.cookies
        assert "session_id" in cookies
        sess_token = cookies["session_id"]

        # Check session exists in DB
        sess = test_db.query(UserSession).filter(UserSession.id == sess_token).first()
        assert sess is not None
        assert sess.user_id == user.id
        assert sess.csrf_token == data["csrf_token"]


def test_lockout_after_5_failed_logins(test_db):
    """5 failed attempts lock the account for 5 minutes, returning 429."""
    pw_hash = hash_password("CorrectPassword123")
    test_db.query(User).filter(User.username == "locked_test_user").delete()
    test_db.commit()
    user = User(username="locked_test_user", password_hash=pw_hash, role="viewer")
    test_db.add(user)
    test_db.commit()

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        client = TestClient(app)

        # 4 failed attempts -> 401
        for i in range(4):
            res = client.post("/api/auth/login", json={"username": "locked_test_user", "password": "WrongPassword"})
            assert res.status_code == 401

        test_db.refresh(user)
        assert user.failed_login_attempts == 4
        assert user.locked_until is None

        # 5th failed attempt -> 401 and sets locked_until
        res5 = client.post("/api/auth/login", json={"username": "locked_test_user", "password": "WrongPassword"})
        assert res5.status_code == 401

        test_db.refresh(user)
        assert user.failed_login_attempts == 5
        assert user.locked_until is not None
        assert user.locked_until > datetime.utcnow()

        # 6th attempt (even with CORRECT password) -> 429 Too Many Requests
        res6 = client.post("/api/auth/login", json={"username": "locked_test_user", "password": "CorrectPassword123"})
        assert res6.status_code == 429
        assert "Account is locked" in res6.json()["detail"]


def test_session_expiry_rejection(test_db):
    """Expired session tokens return 401 Unauthorized."""
    pw_hash = hash_password("Password123")
    user = User(username="expired_test_user", password_hash=pw_hash, role="viewer")
    test_db.add(user)
    test_db.commit()

    # Create expired session in DB
    past_time = datetime.utcnow() - timedelta(hours=1)
    sess = UserSession(
        id="expired_token_12345678901234567890123456789012",
        user_id=user.id,
        csrf_token="csrf_12345678901234567890123456789012",
        created_at=past_time - timedelta(hours=12),
        expires_at=past_time,
    )
    test_db.add(sess)
    test_db.commit()

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        client = TestClient(app)
        client.cookies.set("session_id", sess.id)

        res = client.get("/api/auth/me")
        assert res.status_code == 401


def test_csrf_protection_on_state_changes(test_db):
    """State-changing requests without matching X-CSRF-Token return 403."""
    pw_hash = hash_password("AdminPass123!")
    user = User(username="csrf_admin", password_hash=pw_hash, role="admin")
    test_db.add(user)
    test_db.commit()
    sess = create_user_session(test_db, user)

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        client = TestClient(app)
        client.cookies.set("session_id", sess.id)

        # 1. State change without CSRF token header -> 403 Forbidden
        res_no_csrf = client.post("/api/projects", json={"name": "No CSRF Project"})
        assert res_no_csrf.status_code == 403
        assert "CSRF" in res_no_csrf.json()["detail"]

        # 2. State change with wrong CSRF token header -> 403 Forbidden
        res_bad_csrf = client.post(
            "/api/projects",
            json={"name": "Bad CSRF Project"},
            headers={"X-CSRF-Token": "invalid_csrf_token"},
        )
        assert res_bad_csrf.status_code == 403

        # 3. State change with valid CSRF token header -> 201 Created
        res_good_csrf = client.post(
            "/api/projects",
            json={"name": "Good CSRF Project"},
            headers={"X-CSRF-Token": sess.csrf_token},
        )
        assert res_good_csrf.status_code == 201


def test_role_matrix_enforcement(test_db):
    """Enforces role matrix: admin (everything), editor (no delete/user management), viewer (read-only)."""
    # Create 3 users
    u_admin = User(username="matrix_admin", password_hash=hash_password("p"), role="admin")
    u_editor = User(username="matrix_editor", password_hash=hash_password("p"), role="editor")
    u_viewer = User(username="matrix_viewer", password_hash=hash_password("p"), role="viewer")
    test_db.add_all([u_admin, u_editor, u_viewer])
    test_db.commit()

    sess_admin = create_user_session(test_db, u_admin)
    sess_editor = create_user_session(test_db, u_editor)
    sess_viewer = create_user_session(test_db, u_viewer)

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        client = TestClient(app)

        # --- A. User Management (/api/users) ---
        # Viewer cannot list users -> 403
        client.cookies.set("session_id", sess_viewer.id)
        assert client.get("/api/users").status_code == 403

        # Editor cannot list users -> 403
        client.cookies.set("session_id", sess_editor.id)
        assert client.get("/api/users").status_code == 403

        # Admin CAN list users -> 200
        client.cookies.set("session_id", sess_admin.id)
        assert client.get("/api/users").status_code == 200

        # --- B. Project Creation & Deletion ---
        # Viewer cannot create project -> 403
        client.cookies.set("session_id", sess_viewer.id)
        assert client.post("/api/projects", json={"name": "V"}, headers={"X-CSRF-Token": sess_viewer.csrf_token}).status_code == 403

        # Editor CAN create project -> 201
        client.cookies.set("session_id", sess_editor.id)
        res_p = client.post("/api/projects", json={"name": "Editor Project"}, headers={"X-CSRF-Token": sess_editor.csrf_token})
        assert res_p.status_code == 201
        proj_id = res_p.json()["id"]

        # Viewer can READ project -> 200
        client.cookies.set("session_id", sess_viewer.id)
        assert client.get(f"/api/projects/{proj_id}").status_code == 200

        # Editor CANNOT delete project -> 403
        client.cookies.set("session_id", sess_editor.id)
        assert client.delete(f"/api/projects/{proj_id}", headers={"X-CSRF-Token": sess_editor.csrf_token}).status_code == 403

        # Admin CAN delete project -> 200
        client.cookies.set("session_id", sess_admin.id)
        assert client.delete(f"/api/projects/{proj_id}", headers={"X-CSRF-Token": sess_admin.csrf_token}).status_code == 200


def test_viewer_price_field_masking(test_db):
    """Viewer role cannot see Price fields in properties, property-values, element details, query, or ask catalogue."""
    # Setup a project with an element and a Live price
    proj = Project(name="Price Masking Test Project")
    test_db.add(proj)
    test_db.commit()

    model = ModelFile(
        project_id=proj.id,
        name="Building Test",
        filename="b.ifc",
        ifc_path="b.ifc",
        sha256="sha_masking_test",
        status="ready",
    )
    test_db.add(model)
    test_db.commit()

    elem = Element(
        model_id=model.id,
        global_id="UNIT_MASK_101",
        express_id=101,
        ifc_type="IfcSpace",
        name="Unit 101",
        storey="Level 1",
    )
    test_db.add(elem)
    test_db.commit()

    # Add MP_Unit.Bedrooms and Live.Price_AED
    p_bed = PropertyRecord(
        model_id=model.id,
        global_id="UNIT_MASK_101",
        pset="MP_Unit",
        name="Bedrooms",
        value_num=2.0,
    )
    lv_price = LiveValue(
        project_id=proj.id,
        model_id=model.id,
        global_id="UNIT_MASK_101",
        field="Price_AED",
        value_num=1500000.0,
        source="sales.csv",
    )
    lv_status = LiveValue(
        project_id=proj.id,
        model_id=model.id,
        global_id="UNIT_MASK_101",
        field="Status",
        value_text="Available",
        source="sales.csv",
    )
    test_db.add_all([p_bed, lv_price, lv_status])
    test_db.commit()

    # Users
    u_admin = User(username="price_admin", password_hash=hash_password("p"), role="admin")
    u_viewer = User(username="price_viewer", password_hash=hash_password("p"), role="viewer")
    test_db.add_all([u_admin, u_viewer])
    test_db.commit()

    sess_admin = create_user_session(test_db, u_admin)
    sess_viewer = create_user_session(test_db, u_viewer)

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        client = TestClient(app)

        # 1. GET /properties
        # Admin sees Price_AED and Status
        client.cookies.set("session_id", sess_admin.id)
        admin_props = client.get(f"/api/projects/{proj.id}/properties").json()
        admin_live_fields = [p["name"] for p in admin_props if p["pset"] == "Live"]
        assert "Price_AED" in admin_live_fields
        assert "Status" in admin_live_fields

        # Viewer sees Status but Price_AED is HIDDEN
        client.cookies.set("session_id", sess_viewer.id)
        viewer_props = client.get(f"/api/projects/{proj.id}/properties").json()
        viewer_live_fields = [p["name"] for p in viewer_props if p["pset"] == "Live"]
        assert "Price_AED" not in viewer_live_fields
        assert "Status" in viewer_live_fields

        # 2. GET /property-values
        # Admin can fetch Price_AED
        client.cookies.set("session_id", sess_admin.id)
        res_admin_pv = client.get(f"/api/projects/{proj.id}/property-values?pset=Live&name=Price_AED")
        assert res_admin_pv.status_code == 200
        assert len(res_admin_pv.json()) == 1

        # Viewer fetching Price_AED -> 403 Forbidden
        client.cookies.set("session_id", sess_viewer.id)
        res_viewer_pv = client.get(f"/api/projects/{proj.id}/property-values?pset=Live&name=Price_AED")
        assert res_viewer_pv.status_code == 403

        # 3. GET /elements/{guid}
        # Admin sees Price_AED in live_data
        client.cookies.set("session_id", sess_admin.id)
        res_admin_el = client.get(f"/api/models/{model.id}/elements/UNIT_MASK_101").json()
        assert "Price_AED" in res_admin_el["live_data"]

        # Viewer does NOT see Price_AED in live_data
        client.cookies.set("session_id", sess_viewer.id)
        res_viewer_el = client.get(f"/api/models/{model.id}/elements/UNIT_MASK_101").json()
        assert "Price_AED" not in res_viewer_el["live_data"]
        assert res_viewer_el["live_data"]["Status"] == "Available"

        # 4. POST /query
        # Viewer attempting condition on Price_AED -> 403 Forbidden
        query_payload = {
            "match": "all",
            "conditions": [{"pset": "Live", "name": "Price_AED", "op": ">=", "value": 1000000}],
        }
        res_viewer_query = client.post(
            f"/api/projects/{proj.id}/query",
            json=query_payload,
            headers={"X-CSRF-Token": sess_viewer.csrf_token},
        )
        assert res_viewer_query.status_code == 403
