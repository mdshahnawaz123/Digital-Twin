"""Buyer / investor share links: one project, read-only, no account, no prices, no AI, until expiry or revoke."""
import hashlib
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.database import get_session_factory
from app.main import app
from app.models import ProjectGuest, ShareLink, Unit, UnitCommercial, User, UserSession
from tests.test_f2_firms import _client, two_firms  # noqa: F401  (fixture)

PTS = [{"x": float(i), "y": 1.6, "z": 0.0, "yaw": 0.0, "pitch": 0.0, "t": float(i)} for i in range(5)]


def _unit(project_id, key="A-101", price=1_250_000.0):
    db = get_session_factory()()
    try:
        u = Unit(project_id=project_id, unit_key=key, sort_key=key, building="A", storey="L1", unit_type="2BR", key_source="excel")
        db.add(u)
        db.commit()
        db.add(UnitCommercial(project_id=project_id, unit_key=key, status="available", price=price, currency="AED"))
        db.commit()
    finally:
        db.close()


def _make(env_firm, **body):
    c, h = _client(env_firm["users"]["editor"])
    r = c.post(f"/api/projects/{env_firm['project']}/share-links", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _open(token):
    c = TestClient(app)
    r = c.post("/api/share/open", json={"token": token})
    return c, r


def test_share_link_opens_one_project_read_only_without_prices(two_firms):  # noqa: F811  (pytest fixture)
    a, b = two_firms["A"], two_firms["B"]
    _unit(a["project"])
    link = _make(a, kind="unit", target="A-101", label="Mr Khan - A-101", days=14)
    assert link["url"].endswith(f"/#share={link['token']}") and link["state"] == "active"
    c, r = _open(link["token"])
    assert r.status_code == 200 and r.json()["kind"] == "unit" and r.json()["target"] == "A-101"
    assert "session_id" in c.cookies

    me = c.get("/api/share/me").json()
    assert me["share"] is True and me["project_id"] == a["project"] and me["label"] == "Mr Khan - A-101"
    assert [p["id"] for p in c.get("/api/projects").json()] == [a["project"]]
    assert c.get(f"/api/projects/{a['project']}").status_code == 200
    assert c.get(f"/api/models/{a['model']}").status_code == 200
    assert c.get(f"/api/projects/{b['project']}").status_code == 404  # another firm
    units = c.get(f"/api/projects/{a['project']}/units").json()["units"]
    assert units and all(u.get("price") in (None, "") for u in units)  # viewer: no prices
    assert "1250000" not in c.get(f"/api/projects/{a['project']}/units").text

    # read-only: no changes, no AI questions, even with the session's own CSRF token
    sess = c.get("/api/auth/status").json()
    h = {"X-CSRF-Token": sess["csrf_token"]}
    assert c.post(f"/api/projects/{a['project']}/issues", json={"title": "x"}, headers=h).status_code == 403
    assert c.post(f"/api/projects/{a['project']}/viewpoints", json={}, headers=h).status_code == 403
    r_ask = c.post(f"/api/projects/{a['project']}/ask", json={"question": "how many units?"}, headers=h)
    assert r_ask.status_code == 403 and "view-only" in r_ask.json()["detail"]  # no AI questions on the firm's key
    assert c.get("/api/users").status_code == 403
    assert c.get(f"/api/projects/{a['project']}/share-links").status_code == 403  # cannot see other links

    # editors see the view count
    ce, he = _client(a["users"]["editor"])
    row = ce.get(f"/api/projects/{a['project']}/share-links", headers=he).json()["links"][0]
    assert row["view_count"] == 1 and row["last_viewed_at"] and "token" not in row


def test_share_account_cannot_sign_in_or_be_made_by_hand(two_firms):  # noqa: F811  (pytest fixture)
    a = two_firms["A"]
    _make(a, kind="project", label="Investor deck")
    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username.like("share:%")).one()
        assert u.role == "viewer" and u.org_id != a["org"]
        uname = u.username
    finally:
        db.close()
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": uname, "password": "anything"}).status_code == 401
    ca, ha = _client(a["users"]["admin"])
    assert ca.post("/api/users", json={"username": "share:fake", "password": "Passw0rd!x", "role": "viewer"}, headers=ha).status_code == 400
    # share accounts are not listed as people / guests of the firm
    assert all(not x["username"].startswith("share:") for x in ca.get("/api/users", headers=ha).json())
    assert all(not g["username"].startswith("share:") for g in ca.get(f"/api/projects/{a['project']}/guests", headers=ha).json())


def test_revoke_and_expiry_end_access_at_once(two_firms):  # noqa: F811  (pytest fixture)
    a = two_firms["A"]
    link = _make(a, kind="project")
    c, r = _open(link["token"])
    assert r.status_code == 200 and c.get(f"/api/projects/{a['project']}").status_code == 200
    ce, he = _client(a["users"]["editor"])
    assert ce.delete(f"/api/projects/{a['project']}/share-links/{link['id']}", headers=he).status_code == 200
    assert c.get(f"/api/projects/{a['project']}").status_code == 401  # session ended
    assert _open(link["token"])[1].status_code == 404  # link dead
    assert ce.get(f"/api/projects/{a['project']}/share-links", headers=he).json()["links"][0]["state"] == "revoked"

    link2 = _make(a, kind="project", days=3)
    c2, r2 = _open(link2["token"])
    assert r2.status_code == 200
    db = get_session_factory()()
    try:
        sl = db.get(ShareLink, link2["id"])
        past = datetime.utcnow() - timedelta(seconds=1)
        sl.expires_at = past
        db.query(ProjectGuest).filter(ProjectGuest.user_id == sl.user_id).update({ProjectGuest.expires_at: past})
        db.commit()
        # the session never outlives the link (12 h at most)
        s = db.query(UserSession).filter(UserSession.user_id == sl.user_id).one()
        assert s.expires_at <= sl.created_at + timedelta(days=3)
    finally:
        db.close()
    assert c2.get(f"/api/projects/{a['project']}").status_code == 404  # guest access over
    assert _open(link2["token"])[1].status_code == 404


def test_rules_for_making_links(two_firms):  # noqa: F811  (pytest fixture)
    a, b = two_firms["A"], two_firms["B"]
    ce, he = _client(a["users"]["editor"])
    pid = a["project"]
    assert ce.post(f"/api/projects/{pid}/share-links", json={"kind": "unit", "target": "nope"}, headers=he).status_code == 400
    assert ce.post(f"/api/projects/{pid}/share-links", json={"kind": "tour", "target": "0" * 32}, headers=he).status_code == 400
    assert ce.post(f"/api/projects/{pid}/share-links", json={"kind": "x"}, headers=he).status_code == 400
    assert ce.post(f"/api/projects/{pid}/share-links", json={"kind": "project", "days": 91}, headers=he).status_code == 422
    tour = ce.post(f"/api/projects/{pid}/tours", json={"name": "Lobby to roof", "points": PTS}, headers=he).json()
    link = _make(a, kind="tour", target=tour["id"], label="Launch tour")
    assert link["kind"] == "tour"
    db = get_session_factory()()
    try:
        assert db.get(ShareLink, link["id"]).token_hash == hashlib.sha256(link["token"].encode()).hexdigest()
    finally:
        db.close()
    cv, hv = _client(a["users"]["viewer"])
    assert cv.post(f"/api/projects/{pid}/share-links", json={"kind": "project"}, headers=hv).status_code == 403
    cb, hb = _client(b["users"]["editor"])  # another firm cannot list, make or revoke A's links
    assert cb.get(f"/api/projects/{pid}/share-links", headers=hb).status_code == 404
    assert cb.post(f"/api/projects/{pid}/share-links", json={"kind": "project"}, headers=hb).status_code == 404
    assert cb.delete(f"/api/projects/{b['project']}/share-links/{link['id']}", headers=hb).status_code == 404
    # opening a link while signed in as staff replaces that browser's session with the view-only one
    c, hh = _client(a["users"]["admin"])
    assert c.post("/api/share/open", json={"token": link["token"]}).status_code == 200
    assert c.get("/api/share/me").json()["share"] is True
