import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Provider, Settings
from app.main import create_app
from app.security import random_token
from tests.paddle_stand_in import Paddle

SERVICE_KEY = "s" * 40
ACCOUNT = "https://account.example.com"
SPACIO = "https://spacio.example.com"
TWIN = "https://twin.example.com"


class FakeProviders:
    """Stands in for Google, Microsoft, Facebook, GitHub and Paddle over HTTP."""
    def __init__(self):
        self.profiles = {}     # code -> (provider, profile dict)
        self.paddle_checkout = "https://pay.example.com/checkout?_ptxn=txn_1"
        self.paddle = Paddle(self.paddle_checkout)
        self.paddle_calls = self.paddle.calls
        self.apps = {"summary": {}, "down": set()}       # what the apps would delete, and the ones that do not answer

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "POST" and ("oauth2.googleapis.com/token" in url or "login.microsoftonline.com" in url
                                         or "graph.facebook.com/v19.0/oauth/access_token" in url or "github.com/login/oauth/access_token" in url):
            form = parse_qs(request.content.decode())
            code = form.get("code", [""])[0]
            if code not in self.profiles:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "at-" + code})
        auth = request.headers.get("authorization", "")
        code = auth.replace("Bearer at-", "")
        prof = self.profiles.get(code, (None, {}))[1]
        if "openidconnect.googleapis.com" in url or "graph.microsoft.com/oidc/userinfo" in url:
            return httpx.Response(200, json=prof)
        if "graph.facebook.com/v19.0/me" in url:
            return httpx.Response(200, json=prof)
        if url.endswith("api.github.com/user"):
            return httpx.Response(200, json={k: v for k, v in prof.items() if k != "emails"})
        if url.endswith("api.github.com/user/emails"):
            return httpx.Response(200, json=prof.get("emails", []))
        if url.endswith(("/internal/delete-user", "/internal/account-summary")):
            app = request.headers["host"]
            if url.endswith("/internal/delete-user"):
                self.paddle_calls.append(("DELETE-USER", url, json.loads(request.content), request.headers.get("x-service-key")))
            if app in self.apps["down"]:
                raise httpx.ConnectError("no answer", request=request)
            return httpx.Response(200, json={"ok": True, **({} if url.endswith("delete-user") else {"counts": {}, "shared": [], **self.apps["summary"].get(app, {})})})
        if request.url.host == "sandbox-api.paddle.com":
            return self.paddle.handler(request)
        return httpx.Response(404, json={"error": "not mocked", "url": url})



@pytest.fixture
def fake():
    return FakeProviders()


def make_settings(**kw):
    base = dict(base_url=ACCOUNT, app_origins=(SPACIO, TWIN), cookie_domain=None, database_url="sqlite://", service_key=SERVICE_KEY,
                providers={p: Provider(f"{p}-id", f"{p}-secret") for p in ("google", "microsoft", "facebook", "github")},
                paddle_api_key="pdl_sdbx_apikey_test", paddle_webhook_secret="pdl_ntfset_test", paddle_price_id="pri_monthly",
                admin_emails=frozenset({"owner@example.com"}), rate_limit_per_min=0)
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def make_client(fake):
    def _make(**kw):
        http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
        return TestClient(create_app(make_settings(**kw), http=http), base_url=ACCOUNT)
    return _make


@pytest.fixture
def client(make_client):
    with make_client() as c:
        yield c


def sign_in(c, fake, provider="google", profile=None, next_url=SPACIO + "/app.html"):
    """Browser sign-in; returns (final redirect location, session token)."""
    r = c.get("/login", params={"next": next_url})
    assert r.status_code == 200, r.text
    rid = re.search(rf"/auth/login/{provider}\?req=([A-Za-z0-9_\-]+)", r.text).group(1)
    r = c.get(f"/auth/login/{provider}", params={"req": rid}, follow_redirects=False)
    assert r.status_code == 302, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = random_token(12)
    fake.profiles[code] = (provider, profile or {"sub": "g-1", "email": "Ana@Example.com", "email_verified": True, "name": "Ana"})
    r = c.get(f"/auth/callback/{provider}", params={"state": q["state"][0], "code": code}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"], c.cookies.get("rea_session")


def internal(c, path, body, key=SERVICE_KEY):
    return c.post(path, json=body, headers={"X-Service-Key": key})
