"""Every route that changes data checks the CSRF token (review 2026-11-09: 21 older routes did not).
The only exceptions are routes that cannot have a session token yet, or check it themselves."""
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password, verify_csrf
from app.database import get_session_factory
from app.main import app
from app.models import Project, User

EXEMPT = {
    ("POST", "/api/auth/login"),         # no session yet
    ("POST", "/api/auth/logout"),        # ends the session; nothing else changes
    ("POST", "/api/invitations/accept"), # works signed out; checks the token itself when signed in
    ("POST", "/api/share/open"),         # opening a share link: no session yet
    ("POST", "/internal/delete-user"),   # web version, server to server: checked with the account service key, no browser session
    ("POST", "/internal/account-summary"),   # the same, and it changes nothing
}


def _routes():
    found = []

    def deps(d, acc):
        for s in d.dependencies:
            acc.add(s.call)
            deps(s, acc)
        return acc

    def extract(rl, prefix="", outer=()):
        for r in rl:
            if isinstance(r, APIRoute):
                found.append((prefix + r.path, r.methods, deps(r.dependant, set()) | set(outer)))
            elif hasattr(r, "original_router"):
                ic = r.include_context
                extract(r.original_router.routes, prefix + (ic.prefix or ""),
                        outer + tuple(getattr(d, "dependency", None) for d in (ic.dependencies or [])))
            elif hasattr(r, "routes"):
                extract(r.routes, prefix, outer)

    extract(app.routes)
    return found


def test_every_changing_route_checks_csrf():
    routes = _routes()
    assert len(routes) > 100, "the route walk must see the included routers"
    missing = sorted((m, p) for p, ms, c in routes for m in ms
                     if m in ("POST", "PUT", "PATCH", "DELETE") and verify_csrf not in c and (m, p) not in EXEMPT)
    assert missing == [], f"routes that change data without a CSRF check: {missing}"


def test_issue_without_token_is_refused(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="csrf_editor", password_hash=hash_password("CsrfPassw0rd!"), role="editor")
        p = Project(name="CSRF project")
        db.add_all([u, p])
        db.commit()
        s = create_user_session(db, u)
        sid, token, pid = s.id, s.csrf_token, p.id
    finally:
        db.close()
    c = TestClient(app)
    c.cookies.set("session_id", sid)
    body = {"title": "Crack in slab"}
    assert c.post(f"/api/projects/{pid}/issues", json=body).status_code == 403
    assert c.post(f"/api/projects/{pid}/issues", json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert c.post(f"/api/projects/{pid}/issues", json=body, headers={"X-CSRF-Token": token}).status_code in (200, 201)
    assert c.get(f"/api/projects/{pid}/issues").status_code == 200  # reading needs no token


def test_imports_refuse_files_over_the_limit(monkeypatch):
    """Review 2026-11-09: import routes read at most 25 MB (before, the whole file went into memory)."""
    import app.uploads as up
    monkeypatch.setattr(up, "IMPORT_MAX_BYTES", 1000)
    monkeypatch.setattr(up.read_limited, "__defaults__", (1000,))
    db = get_session_factory()()
    try:
        p = Project(name="Upload limit project")
        db.add(p)
        db.commit()
        pid = p.id
    finally:
        db.close()
    c = TestClient(app)  # sign-in off: no token needed
    big = b"a,b\n" + b"1,2\n" * 600
    for url in (f"/api/projects/{pid}/programme/import", f"/api/projects/{pid}/cost/rates/import",
                f"/api/projects/{pid}/commercial/import", f"/api/projects/{pid}/issues/import-bcf",
                f"/api/projects/{pid}/units/excel-schedule"):
        r = c.post(url, files={"file": ("big.csv", big, "text/csv")})
        assert r.status_code == 413, (url, r.status_code, r.text[:200])
