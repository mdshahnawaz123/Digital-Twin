import re
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import ACCOUNT, SPACIO, TWIN, internal, make_settings, sign_in


def test_sign_in_returns_to_the_app_with_500_credits(client, fake):
    loc, tok = sign_in(client, fake)
    assert loc == SPACIO + "/app.html" and tok
    st = internal(client, "/internal/session", {"token": tok}).json()
    assert st["credits"] == 500 and st["user"]["email"] == "ana@example.com" and st["plan"] == "credits"
    # the same account again (new browser session): no new credits; one account covers both apps
    client.cookies.delete("rea_session")
    loc2, tok2 = sign_in(client, fake, next_url=TWIN + "/")
    assert loc2 == TWIN + "/" and internal(client, "/internal/session", {"token": tok2}).json()["credits"] == 500


def test_cookie_flags(make_client, fake):
    with make_client(cookie_domain=".example.com") as c:
        r = c.get("/login", params={"next": SPACIO + "/"})
        rid = re.search(r"req=([A-Za-z0-9_\-]+)", r.text).group(1)
        q = parse_qs(urlparse(c.get("/auth/login/google", params={"req": rid}, follow_redirects=False).headers["location"]).query)
        fake.profiles["c1"] = ("google", {"sub": "x", "email": "x@example.com", "email_verified": True})
        r = c.get("/auth/callback/google", params={"state": q["state"][0], "code": "c1"}, follow_redirects=False)
        sc = [h for h in r.headers.get_list("set-cookie") if h.startswith("rea_session=")][0].lower()
        assert "httponly" in sc and "secure" in sc and "samesite=lax" in sc and "domain=.example.com" in sc


def test_next_never_leaves_our_sites(client, fake):
    for bad in ("https://evil.example.net/phish", "//evil.com/x", "javascript:alert(1)", "https://spacio.example.com.evil.net/", "/\\evil.com"):
        client.cookies.delete("rea_session")
        loc, _ = sign_in(client, fake, next_url=bad)
        assert loc == "/", (bad, loc)   # falls back to the home page on our own site
    client.cookies.delete("rea_session")
    assert sign_in(client, fake, next_url="/")[0] == "/"


def test_login_bound_to_the_browser_that_started_it(client, fake):
    r = client.get("/login", params={"next": SPACIO + "/"})
    rid = re.search(r"req=([A-Za-z0-9_\-]+)", r.text).group(1)
    q = parse_qs(urlparse(client.get("/auth/login/google", params={"req": rid}, follow_redirects=False).headers["location"]).query)
    fake.profiles["c2"] = ("google", {"sub": "y", "email": "y@example.com", "email_verified": True})
    # another browser (no binding cookie) cannot finish this sign-in: stops login CSRF
    other = TestClient(client.app, base_url=ACCOUNT)
    assert other.get("/auth/callback/google", params={"state": q["state"][0], "code": "c2"}, follow_redirects=False).status_code == 400


def test_state_single_use_and_forged(client, fake):
    assert client.get("/auth/callback/google", params={"state": "forged", "code": "x"}).status_code == 400
    r = client.get("/login")
    rid = re.search(r"req=([A-Za-z0-9_\-]+)", r.text).group(1)
    q = parse_qs(urlparse(client.get("/auth/login/google", params={"req": rid}, follow_redirects=False).headers["location"]).query)
    fake.profiles["c3"] = ("google", {"sub": "z", "email": "z@example.com", "email_verified": True})
    assert client.get("/auth/callback/google", params={"state": q["state"][0], "code": "c3"}, follow_redirects=False).status_code == 303
    assert client.get("/auth/callback/google", params={"state": q["state"][0], "code": "c3"}, follow_redirects=False).status_code == 400


def test_provider_redirect(client):
    r = client.get("/login")
    for label in ("Google", "Microsoft", "Facebook", "GitHub"):
        assert f"Continue with {label}" in r.text
    rid = re.search(r"req=([A-Za-z0-9_\-]+)", r.text).group(1)
    loc = client.get("/auth/login/microsoft", params={"req": rid}, follow_redirects=False).headers["location"]
    q = parse_qs(urlparse(loc).query)
    assert loc.startswith("https://login.microsoftonline.com/common/") and q["code_challenge_method"] == ["S256"] and "client_secret" not in loc


def test_already_signed_in_skips_the_page(client, fake):
    sign_in(client, fake)
    r = client.get("/login", params={"next": TWIN + "/x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == TWIN + "/x"


def test_logout_needs_csrf_and_ends_session(client, fake):
    _, tok = sign_in(client, fake)
    page = client.get("/").text
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', page).group(1)
    # wrong token: session kept
    assert client.post("/logout", data={"csrf": "0" * 64}).status_code == 403
    assert internal(client, "/internal/session", {"token": tok}).status_code == 200
    # cross-site post refused
    assert client.post("/logout", data={"csrf": csrf}, headers={"Origin": "https://evil.example.net"}).status_code == 403
    client.post("/logout", data={"csrf": csrf}, headers={"Origin": ACCOUNT})
    assert internal(client, "/internal/session", {"token": tok}).status_code == 401


def test_internal_needs_service_key(client, fake):
    _, tok = sign_in(client, fake)
    assert internal(client, "/internal/session", {"token": tok}, key="wrong" * 10).status_code == 401
    assert client.post("/internal/session", json={"token": tok}).status_code == 401
    assert internal(client, "/internal/session", {"token": "x" * 30}).status_code == 401


def test_linking_only_on_verified_email(client, fake):
    _, g = sign_in(client, fake, "google", {"sub": "g-1", "email": "ana@example.com", "email_verified": True})
    client.cookies.clear()
    _, gh = sign_in(client, fake, "github", {"id": 7, "login": "ana", "emails": [{"email": "ana@example.com", "primary": True, "verified": True}]})
    a = internal(client, "/internal/session", {"token": g}).json()["user"]["id"]
    b = internal(client, "/internal/session", {"token": gh}).json()["user"]["id"]
    assert a == b
    client.cookies.clear()
    _, ms = sign_in(client, fake, "microsoft", {"sub": "m-1", "email": "ana@example.com"})
    assert internal(client, "/internal/session", {"token": ms}).json()["user"]["id"] != a


def test_free_credits_per_device(make_client, fake):
    with make_client(max_free_per_device=2) as c:
        toks = []
        for i in range(3):
            c.cookies.delete("rea_session")
            _, t = sign_in(c, fake, "google", {"sub": f"u{i}", "email": f"u{i}@x.com", "email_verified": True})
            toks.append(internal(c, "/internal/session", {"token": t}).json()["credits"])
        assert toks == [500, 500, 0]


def test_headers_and_no_docs(client):
    r = client.get("/healthz")
    assert r.headers["x-frame-options"] == "DENY" and "form-action 'self'" in r.headers["content-security-policy"]
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_account_page_requires_sign_in(client, fake):
    r = client.get("/", follow_redirects=False)     # signed out: the public front page, with no account data on it
    assert r.status_code == 200 and 'href="/login?next=%2F"' in r.text
    assert "free credits left" not in r.text and 'name="csrf"' not in r.text and "Delete my account" not in r.text
    sign_in(client, fake)
    page = client.get("/").text
    assert "500 of 500 free credits left" in page and "Subscribe monthly" in page and "Open ArchiTwin Concept" in page and "Open ArchiTwin Hub" in page


def test_delete_account_and_tell_the_apps(make_client, fake):
    with make_client(app_internal_urls=("http://spacio:8080", "http://twin:8000")) as client:
        _, tok = sign_in(client, fake)
        uid = internal(client, "/internal/session", {"token": tok}).json()["user"]["id"]
        csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', client.get("/").text).group(1)
        assert client.post("/account/delete", data={"csrf": csrf, "confirm": "delete "}).status_code == 200
        assert internal(client, "/internal/session", {"token": tok}).status_code == 401
        calls = [c for c in fake.paddle_calls if c[0] == "DELETE-USER"]
        assert [c[1] for c in calls] == ["http://spacio:8080/internal/delete-user", "http://twin:8000/internal/delete-user"]
        assert all(c[2] == {"user_id": uid} and c[3] == "s" * 40 for c in calls)


def test_settings_validation():
    import pytest
    with pytest.raises(RuntimeError):
        create_app(make_settings(service_key="short"))
    with pytest.raises(RuntimeError):
        create_app(make_settings(app_origins=("http://spacio.example.com",)))


def test_home_shows_both_apps_after_one_sign_in(client, fake):
    """No destination given: sign-in lands on the home page, which opens both apps."""
    loc, _ = sign_in(client, fake, next_url="")
    assert loc == "/"
    page = client.get("/").text
    assert page.count('class="door"') == 2
    assert "Open ArchiTwin Concept" in page and "Open ArchiTwin Hub" in page and "Sign out of both apps" in page


def test_intro_media_served_from_a_fixed_list(client):
    r = client.get("/media/intro.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4" and len(r.content) == 100
    assert "media-src 'self'" in r.headers["content-security-policy"] and "max-age" in r.headers["cache-control"]
    assert client.get("/media/intro-poster.jpg").headers["content-type"] == "image/jpeg"
    for bad in ("../main.py", "..%2Fmain.py", "main.py", "intro.MP4"):
        assert client.get("/media/" + bad).status_code == 404
    assert "/media/intro.mp4" not in client.get("/").text     # 2 MB: only behind a link on the signed-in home page
