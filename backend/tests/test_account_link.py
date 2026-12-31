"""Web version (MT_HOSTED=1): sign-in with the shared REA account, a firm of one's own, credits for heavy actions,
sessions that end with the account session, and account deletion. The account service is stood in for."""
import pytest
from fastapi.testclient import TestClient

from app import account_link as al
from app.database import get_session_factory
from app.main import app
from app.models import Organisation, Project, User

KEY = "k" * 40
ACCOUNTS = {"tok-ana": {"id": "a" * 32, "name": "Ana Architect", "email": "ana@example.com"},
            "tok-ben": {"id": "b" * 32, "name": "Ben", "email": None}}


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_HOSTED", "1")
    monkeypatch.setenv("MT_PUBLIC_ORIGIN", "https://twin.example.com")
    monkeypatch.setenv("ACCOUNT_URL", "https://account.example.com")
    monkeypatch.setenv("ACCOUNT_SERVICE_KEY", KEY)
    state = {"credits": {"a" * 32: 2, "b" * 32: 500}, "signed_out": set(), "usage": []}

    def fake_post(path, body):
        acct = ACCOUNTS.get(body.get("token"))
        if not acct or body.get("token") in state["signed_out"]:
            return 401, {"detail": "not signed in"}
        st = {"user": acct, "credits": state["credits"][acct["id"]], "subscription": acct.get("subscription", {"active": False})}
        if path == "/internal/session":
            return 200, st
        if path == "/internal/usage":
            state["usage"].append((body["app"], body["action"]))
            if state["credits"][acct["id"]] <= 0:
                return 402, {**st, "message": "Your 500 free credits are used up.", "subscribe_url": "https://account.example.com/billing/subscribe"}
            state["credits"][acct["id"]] -= 1
            return 200, {**st, "allowed": True}
        return 404, {}

    monkeypatch.setattr(al, "_post", fake_post)
    al._cache.clear()
    yield state
    al._cache.clear()


def signed_in(token):
    c = TestClient(app, follow_redirects=False, base_url="https://testserver")
    c.cookies.set("rea_session", token)
    r = c.get("/api/auth/rea", params={"next": "/viewer"})
    assert r.status_code == 303 and r.headers["location"] == "/viewer", r.text
    st = c.get("/api/auth/status").json()
    return c, {"X-CSRF-Token": st["csrf_token"]}, st


def test_no_account_session_goes_to_the_rea_sign_in(web):
    c = TestClient(app, follow_redirects=False, base_url="https://testserver")
    r = c.get("/api/auth/rea", params={"next": "/p/3"})
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("https://account.example.com/login?next=https%3A%2F%2Ftwin.example.com%2Fapi%2Fauth%2Frea")
    st = c.get("/api/auth/status").json()
    assert st["hosted"] and st["sign_in_url"] == "/api/auth/rea" and not st["authenticated"]


def test_sign_in_creates_user_with_own_firm(web):
    c, h, st = signed_in("tok-ana")
    assert st["authenticated"] and st["username"] == "Ana Architect" and st["role"] == "admin" and st["hosted"]
    assert st["account_url"] == "https://account.example.com/"
    db = get_session_factory()()
    try:
        u = db.query(User).filter(User.username == "rea:" + "a" * 32).one()
        org = db.get(Organisation, u.org_id)
        assert org.name.startswith("Ana Architect") and u.role == "admin" and not u.password_hash.startswith("$2")
        n_orgs = db.query(Organisation).count()
    finally:
        db.close()
    signed_in("tok-ana")                                     # again: same user, no new firm
    db = get_session_factory()()
    try:
        assert db.query(Organisation).count() == n_orgs
        assert db.query(User).filter(User.username == "rea:" + "a" * 32).count() == 1
    finally:
        db.close()


def test_people_do_not_see_each_others_projects(web):
    ca, ha, _ = signed_in("tok-ana")
    r = ca.post("/api/projects", json={"name": "Ana tower"}, headers=ha)
    assert r.status_code in (200, 201), r.text
    pid = r.json()["id"]
    cb, hb, _ = signed_in("tok-ben")
    assert all(p["id"] != pid for p in cb.get("/api/projects").json())
    assert cb.get(f"/api/projects/{pid}").status_code == 404


def test_no_passwords_in_the_web_version(web):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 403


def test_session_ends_with_the_account_session(web):
    c, h, _ = signed_in("tok-ana")
    assert c.get("/api/projects").status_code == 200
    web["signed_out"].add("tok-ana")
    al._cache.clear()
    assert c.get("/api/projects").status_code == 401
    assert not c.get("/api/auth/status").json()["authenticated"]


def test_heavy_actions_spend_credits_then_offer_the_subscription(web):
    c, h, _ = signed_in("tok-ana")
    pid = c.post("/api/projects", json={"name": "Credits"}, headers=h).json()["id"]
    codes = [c.get(f"/api/projects/{pid}/boq.xlsx").status_code for _ in range(3)]
    assert codes[0] != 402 and codes[1] != 402 and codes[2] == 402, codes
    detail = c.get(f"/api/projects/{pid}/materials.xlsx").json()["detail"]
    assert detail["subscribe_url"] == "https://account.example.com/pricing" and "used up" in detail["message"]
    assert ("twin", "export boq") in web["usage"]


def test_account_deletion_removes_user_firm_and_projects(web):
    c, h, _ = signed_in("tok-ben")
    pid = c.post("/api/projects", json={"name": "Ben's"}, headers=h).json()["id"]
    anon = TestClient(app, base_url="https://testserver")
    assert anon.post("/internal/delete-user", json={"user_id": "b" * 32}).status_code == 401
    r = anon.post("/internal/delete-user", json={"user_id": "b" * 32}, headers={"X-Service-Key": KEY})
    assert r.status_code == 200 and r.json()["deleted"] == 1
    db = get_session_factory()()
    try:
        assert db.query(User).filter(User.username == "rea:" + "b" * 32).count() == 0
        assert db.get(Project, pid) is None
    finally:
        db.close()


def test_the_screen_is_told_about_the_persons_own_subscription(web):
    """The state and where to look after it, never a price; nothing while there is no subscription."""
    c, _h, _ = signed_in("tok-ana")
    before = dict(ACCOUNTS["tok-ana"])
    try:
        assert c.get("/api/auth/status").json()["billing"] is None
        for state, active, page in (("past_due", True, "/billing/portal?to=card"), ("ending", True, "/billing/portal"), ("paused", False, "/billing/portal"), ("ended", False, "/pricing")):
            ACCOUNTS["tok-ana"] = {**before, "subscription": {"active": active, "state": state, "ends_at": "2027-01-30T00:00:00+00:00" if state == "ending" else None}}
            al._cache.clear()
            b = c.get("/api/auth/status").json()["billing"]
            assert (b["state"], b["active"], b["url"]) == (state, active, "https://account.example.com" + page)
            assert bool(b["ends_at"]) == (state == "ending")
    finally:
        ACCOUNTS["tok-ana"] = before
        al._cache.clear()


def test_local_install_unchanged(monkeypatch):
    monkeypatch.delenv("MT_HOSTED", raising=False)
    c = TestClient(app)
    assert c.get("/api/auth/rea").status_code == 404
    assert c.post("/internal/delete-user", json={"user_id": "a" * 32}, headers={"X-Service-Key": KEY}).status_code == 404
    assert "hosted" not in {k for k, v in c.get("/api/auth/status").json().items() if v}


def test_hosted_needs_its_settings(monkeypatch):
    monkeypatch.setenv("MT_HOSTED", "1")
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.delenv("ACCOUNT_SERVICE_KEY", raising=False)
    with pytest.raises(RuntimeError):
        al.check_config()
