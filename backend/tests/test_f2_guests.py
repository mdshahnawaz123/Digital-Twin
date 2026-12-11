"""Platform F2 step 2: memberships (one person, several firms, a role in each), project guests (one project, viewer or
editor, optional expiry) and one-time invitations (hashed, single use, 7-day expiry)."""
import hashlib
from datetime import datetime, timedelta

from app.auth import create_user_session
from app.database import get_session_factory
from app.models import Invitation, Membership, Organisation, ProjectGuest, User, UserSession
from tests.test_f2_firms import _client, two_firms  # noqa: F401  (fixture)


def _invite(env_firm, **body):
    c, h = _client(env_firm["users"]["admin"])
    r = c.post("/api/firm/invitations", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _accept_new(token, username, password="Guest-Passw0rd!"):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app).post("/api/invitations/accept", json={"token": token, "username": username, "password": password})


def _sign_in(username):
    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username == username).one()
        s = create_user_session(db, u)
        return {"id": u.id, "sid": s.id, "csrf": s.csrf_token}
    finally:
        db.close()


def test_guest_sees_only_the_invited_project(two_firms):  # noqa: F811  (pytest fixture)
    a, b = two_firms["A"], two_firms["B"]
    inv = _invite(a, kind="guest", role="viewer", project_id=a["project"], guest_days=30)
    r = _accept_new(inv["token"], "guest_viewer")
    assert r.status_code == 200, r.text

    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username == "guest_viewer").one()
        home = db.get(Organisation, u.org_id)
        assert home.name == "Guest: guest_viewer" and u.org_id not in (a["org"], b["org"])  # never lands in a firm
        g = db.query(ProjectGuest).filter(ProjectGuest.user_id == u.id).one()
        assert g.project_id == a["project"] and g.role == "viewer" and g.expires_at is not None
    finally:
        db.close()

    c, h = _client(_sign_in("guest_viewer"))
    assert [p["id"] for p in c.get("/api/projects", headers=h).json()] == [a["project"]]
    assert c.get(f"/api/projects/{a['project']}", headers=h).status_code == 200
    assert c.get(f"/api/projects/{b['project']}", headers=h).status_code == 404
    # viewer guest: cannot add an issue, cannot delete the project, cannot see the firm's users or invitations
    assert c.post(f"/api/projects/{a['project']}/issues", json={"title": "x"}, headers=h).status_code == 403
    assert c.delete(f"/api/projects/{a['project']}", headers=h).status_code == 403
    assert c.get("/api/users", headers=h).json() == [] or c.get("/api/users", headers=h).status_code == 403
    assert c.get(f"/api/projects/{a['project']}/guests", headers=h).status_code in (403, 404)


def test_guest_editor_can_edit_but_never_administer(two_firms):  # noqa: F811  (pytest fixture)
    a = two_firms["A"]
    inv = _invite(a, kind="guest", role="editor", project_id=a["project"])
    assert _accept_new(inv["token"], "guest_editor").status_code == 200
    c, h = _client(_sign_in("guest_editor"))
    assert c.post(f"/api/projects/{a['project']}/issues", json={"title": "From guest"}, headers=h).status_code in (200, 201)
    assert c.delete(f"/api/projects/{a['project']}", headers=h).status_code == 403

    # a guest can never be invited as admin ...
    ca, ha = _client(a["users"]["admin"])
    r = ca.post("/api/firm/invitations", json={"kind": "guest", "role": "admin", "project_id": a["project"]}, headers=ha)
    assert r.status_code == 400
    # ... and even a forged 'admin' guest row counts only as viewer
    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username == "guest_editor").one()
        db.query(ProjectGuest).filter(ProjectGuest.user_id == u.id).update({ProjectGuest.role: "admin"})
        db.commit()
    finally:
        db.close()
    assert c.delete(f"/api/projects/{a['project']}", headers=h).status_code == 403
    assert c.post(f"/api/projects/{a['project']}/issues", json={"title": "x"}, headers=h).status_code == 403


def test_guest_access_expires(two_firms):  # noqa: F811  (pytest fixture)
    a = two_firms["A"]
    inv = _invite(a, kind="guest", role="viewer", project_id=a["project"], guest_days=5)
    assert _accept_new(inv["token"], "guest_expiring").status_code == 200
    c, h = _client(_sign_in("guest_expiring"))
    assert c.get(f"/api/projects/{a['project']}", headers=h).status_code == 200
    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username == "guest_expiring").one()
        db.query(ProjectGuest).filter(ProjectGuest.user_id == u.id).update(
            {ProjectGuest.expires_at: datetime.utcnow() - timedelta(minutes=1)})
        db.commit()
    finally:
        db.close()
    assert c.get(f"/api/projects/{a['project']}", headers=h).status_code == 404
    assert c.get("/api/projects", headers=h).json() == []
    # the firm admin still sees the guest, marked expired, and can remove them
    ca, ha = _client(a["users"]["admin"])
    rows = ca.get(f"/api/projects/{a['project']}/guests", headers=ha).json()
    assert [(g["username"], g["expired"]) for g in rows] == [("guest_expiring", True)]
    assert ca.delete(f"/api/projects/{a['project']}/guests/{rows[0]['user_id']}", headers=ha).status_code == 200


def test_member_switches_firm_and_gets_that_firms_role(two_firms):  # noqa: F811  (pytest fixture)
    a, b = two_firms["A"], two_firms["B"]
    inv = _invite(a, kind="member", role="editor")
    bv = b["users"]["viewer"]  # a viewer at home in firm B
    c, h = _client(bv)
    assert c.post("/api/invitations/accept", json={"token": inv["token"]}).status_code == 403  # signed in: CSRF needed
    assert c.post("/api/invitations/accept", json={"token": inv["token"]}, headers=h).status_code == 200

    firms = c.get("/api/me/firms", headers=h).json()
    assert {(f["id"], f["role"], f["home"], f["active"]) for f in firms["firms"]} == {
        (b["org"], "viewer", True, True), (a["org"], "editor", False, False)}
    # still working in B: A's project is invisible
    assert c.get(f"/api/projects/{a['project']}", headers=h).status_code == 404

    r = c.post("/api/me/firm", json={"org_id": a["org"]}, headers=h)
    assert r.status_code == 200 and r.json()["role"] == "editor"
    assert [p["id"] for p in c.get("/api/projects", headers=h).json()] == [a["project"]]
    assert c.get(f"/api/projects/{b['project']}", headers=h).status_code == 404  # one firm at a time
    assert c.post(f"/api/projects/{a['project']}/issues", json={"title": "Member edit"}, headers=h).status_code in (200, 201)
    assert c.delete(f"/api/projects/{a['project']}", headers=h).status_code == 403  # editor there, not admin

    # A's admin lists the member, cannot delete their account (it is B's), but can remove the membership
    ca, ha = _client(a["users"]["admin"])
    members = ca.get("/api/firm/members", headers=ha).json()
    assert [(m["username"], m["role"], m["home_firm"]) for m in members] == [("f2_B_viewer", "editor", "Firm B")]
    assert ca.delete(f"/api/users/{bv['id']}", headers=ha).status_code == 400
    assert ca.delete(f"/api/firm/members/{members[0]['id']}", headers=ha).status_code == 200
    # the member's sign-in falls back to their home firm, as viewer
    assert c.get(f"/api/projects/{a['project']}", headers=h).status_code == 404
    assert [p["id"] for p in c.get("/api/projects", headers=h).json()] == [b["project"]]
    assert c.post(f"/api/projects/{b['project']}/issues", json={"title": "x"}, headers=h).status_code == 403
    # switching to a firm you do not belong to is refused
    assert c.post("/api/me/firm", json={"org_id": a["org"]}, headers=h).status_code == 404


def test_invitation_is_hashed_single_use_and_expires(two_firms):  # noqa: F811  (pytest fixture)
    a, b = two_firms["A"], two_firms["B"]
    inv = _invite(a, kind="member", role="viewer", note="for the QS")
    token = inv["token"]
    db = get_session_factory()()
    try:
        row = db.get(Invitation, inv["id"])
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in (row.token_hash, row.note)
        assert (row.expires_at - row.created_at).days == 7
    finally:
        db.close()
    # the list never shows tokens
    ca, ha = _client(a["users"]["admin"])
    listed = ca.get("/api/firm/invitations", headers=ha).json()
    assert listed and all("token" not in i for i in listed) and listed[0]["state"] == "open"

    assert _accept_new(token, "new_member").status_code == 200
    assert _accept_new(token, "second_try").status_code == 400  # single use
    assert ca.get("/api/firm/invitations", headers=ha).json()[0]["state"] == "accepted"
    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username == "new_member").one()
        assert u.org_id == a["org"] and u.role == "viewer"  # a new member's home is the inviting firm
        assert db.query(User).filter(User.username == "second_try").first() is None
    finally:
        db.close()

    # expired
    inv2 = _invite(a, kind="member", role="viewer")
    db = get_session_factory()()
    try:
        db.query(Invitation).filter(Invitation.id == inv2["id"]).update(
            {Invitation.expires_at: datetime.utcnow() - timedelta(seconds=1)})
        db.commit()
    finally:
        db.close()
    assert _accept_new(inv2["token"], "too_late").status_code == 400
    # cancelled
    inv3 = _invite(a, kind="member", role="viewer")
    assert ca.delete(f"/api/firm/invitations/{inv3['id']}", headers=ha).status_code == 200
    assert _accept_new(inv3["token"], "cancelled").status_code == 400
    # wrong token
    assert _accept_new("x" * 43, "nobody").status_code == 400
    # another firm's admin cannot see or cancel A's invitations, nor invite guests to A's project
    cb, hb = _client(b["users"]["admin"])
    assert all(i["id"] != inv["id"] for i in cb.get("/api/firm/invitations", headers=hb).json())
    inv4 = _invite(a, kind="member", role="viewer")
    assert cb.delete(f"/api/firm/invitations/{inv4['id']}", headers=hb).status_code == 404
    r = cb.post("/api/firm/invitations", json={"kind": "guest", "role": "viewer", "project_id": a["project"]}, headers=hb)
    assert r.status_code == 404
    # only admins invite
    ce, he = _client(a["users"]["editor"])
    assert ce.post("/api/firm/invitations", json={"kind": "member", "role": "viewer"}, headers=he).status_code == 403


def test_member_admin_role_is_per_firm(two_firms):  # noqa: F811  (pytest fixture)
    """An admin at home is only what the membership says elsewhere, and a member admin can manage that firm."""
    a, b = two_firms["A"], two_firms["B"]
    inv = _invite(b, kind="member", role="admin")
    aa = a["users"]["admin"]
    c, h = _client(aa)
    assert c.post("/api/invitations/accept", json={"token": inv["token"]}, headers=h).status_code == 200
    assert c.post("/api/me/firm", json={"org_id": b["org"]}, headers=h).status_code == 200
    assert {u["username"] for u in c.get("/api/users", headers=h).json()} == {"f2_B_admin", "f2_B_editor", "f2_B_viewer"}
    db = get_session_factory()()
    try:
        m = db.query(Membership).filter(Membership.user_id == aa["id"]).one()
        m.role = "viewer"
        db.commit()
    finally:
        db.close()
    assert c.get("/api/users", headers=h).status_code == 403  # now a viewer in B
    assert c.post("/api/me/firm", json={"org_id": a["org"]}, headers=h).status_code == 200
    assert c.get("/api/users", headers=h).status_code == 200  # admin again at home
    db = get_session_factory()()
    try:
        assert db.get(UserSession, aa["sid"]).active_org_id is None
    finally:
        db.close()


def test_sign_in_status_reports_the_active_firm_and_its_role(two_firms):  # noqa: F811  (pytest fixture)
    """The screen takes its buttons from /api/auth/status, so `role` there is the role in the firm being worked in."""
    a, b = two_firms["A"], two_firms["B"]
    inv = _invite(a, kind="member", role="viewer")
    c, h = _client(b["users"]["admin"])
    assert c.post("/api/invitations/accept", json={"token": inv["token"]}, headers=h).status_code == 200
    s = c.get("/api/auth/status").json()
    assert (s["role"], s["firm_name"], s["firm_count"]) == ("admin", "Firm B", 2)
    assert c.post("/api/me/firm", json={"org_id": a["org"]}, headers=h).status_code == 200
    s = c.get("/api/auth/status").json()
    assert (s["role"], s["firm_name"], s["firm_id"]) == ("viewer", "Firm A", a["org"])
