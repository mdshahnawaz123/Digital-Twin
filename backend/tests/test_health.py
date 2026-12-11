from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "Masterplan Twin"
    assert data["port"] == 8810


def test_api_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "Masterplan Twin"
    assert data["port"] == 8810


def test_cors_policy():
    # Allowed origin: http://127.0.0.1:5173 (Vite dev)
    allowed_response = client.options(
        "/api/health",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed_response.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    assert allowed_response.headers.get("access-control-allow-credentials") is None

    # Disallowed origin
    disallowed_response = client.options(
        "/api/health",
        headers={
            "Origin": "http://evil.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert disallowed_response.headers.get("access-control-allow-origin") is None


def test_health_details_requires_admin_when_auth_enabled(monkeypatch):
    """GET /api/health/details requires admin when sign-in is enabled, while /health and /api/health stay public."""
    from datetime import datetime
    from app.database import get_session_factory
    from app.models import User
    from app.auth import hash_password, create_user_session

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")

    db = get_session_factory()()
    try:
        admin_user = User(username="health_admin", password_hash=hash_password("pw"), role="admin", created_at=datetime.utcnow())
        viewer_user = User(username="health_viewer", password_hash=hash_password("pw"), role="viewer", created_at=datetime.utcnow())
        editor_user = User(username="health_editor", password_hash=hash_password("pw"), role="editor", created_at=datetime.utcnow())
        db.add_all([admin_user, viewer_user, editor_user])
        db.commit()

        token_admin = create_user_session(db, admin_user).id
        token_viewer = create_user_session(db, viewer_user).id
        token_editor = create_user_session(db, editor_user).id
    finally:
        db.close()

    # Public liveness endpoints: stay accessible without auth
    assert client.get("/health").status_code == 200
    assert client.get("/api/health").status_code == 200

    # /api/health/details: unauthenticated -> 401
    assert client.get("/api/health/details").status_code == 401

    # /api/health/details: viewer -> 403
    r_viewer = client.get("/api/health/details", cookies={"session_id": token_viewer})
    assert r_viewer.status_code == 403

    # /api/health/details: editor -> 403
    r_editor = client.get("/api/health/details", cookies={"session_id": token_editor})
    assert r_editor.status_code == 403

    # /api/health/details: admin -> 200
    r_admin = client.get("/api/health/details", cookies={"session_id": token_admin})
    assert r_admin.status_code == 200
    assert "disk_usage" in r_admin.json()

