"""Verify ACCOUNT_TEST_FAKE_OAUTH cannot be turned on in production and works offline on .test hosts."""
import pytest
from fastapi.testclient import TestClient

from app.config import Provider, Settings
from app.main import create_app

KEY = "s" * 40


def test_fake_oauth_rejected_on_https_or_public_host_or_live_paddle():
    # 1. HTTPS production URL -> refused
    with pytest.raises(RuntimeError, match="ACCOUNT_TEST_FAKE_OAUTH"):
        Settings(
            base_url="https://account.example.com",
            app_origins=("https://twin.example.com",),
            service_key=KEY,
            test_fake_oauth=True,
        ).validate()

    # 2. Non-HTTPS public hostname -> refused
    with pytest.raises(RuntimeError, match="ACCOUNT_TEST_FAKE_OAUTH"):
        Settings(
            base_url="http://account.example.com",
            app_origins=("http://twin.rea.test:8811",),
            service_key=KEY,
            test_fake_oauth=True,
        ).validate()

    # 3. Live Paddle mode -> refused on .test host (both http and https)
    with pytest.raises(RuntimeError):
        Settings(
            base_url="http://account.rea.test:8080",
            app_origins=("http://twin.rea.test:8811",),
            service_key=KEY,
            paddle_env="live",
            test_fake_oauth=True,
        ).validate()
    with pytest.raises(RuntimeError, match="ACCOUNT_TEST_FAKE_OAUTH"):
        Settings(
            base_url="https://account.rea.test",
            app_origins=("https://twin.rea.test",),
            service_key=KEY,
            paddle_env="live",
            test_fake_oauth=True,
        ).validate()

    # 4. Public APP_ORIGINS -> refused
    with pytest.raises(RuntimeError, match="ACCOUNT_TEST_FAKE_OAUTH"):
        Settings(
            base_url="http://account.rea.test:8080",
            app_origins=("https://twin.example.com",),
            service_key=KEY,
            test_fake_oauth=True,
        ).validate()


def test_fake_oauth_route_absent_when_disabled():
    s = Settings(
        base_url="http://127.0.0.1:8080",
        app_origins=("http://127.0.0.1:8811",),
        database_url="sqlite://",
        service_key=KEY,
        rate_limit_per_min=0,
        test_fake_oauth=False,
    )
    with TestClient(create_app(s), base_url="http://127.0.0.1:8080") as c:
        assert c.get("/auth/test-fake/authorize").status_code == 404
        assert "Test Account" not in c.get("/login").text


def test_fake_oauth_flow_succeeds_on_dot_test_origin():
    s = Settings(
        base_url="http://account.rea.test:8080",
        app_origins=("http://spacio.rea.test:8081", "http://twin.rea.test:8811"),
        cookie_domain=".rea.test",
        database_url="sqlite://",
        service_key=KEY,
        providers={"fake": Provider("fake-test-client", "fake-test-secret")},
        rate_limit_per_min=0,
        test_fake_oauth=True,
    )
    s.validate()
    with TestClient(create_app(s), base_url="http://account.rea.test:8080") as c:
        r = c.get("/login?next=%2F")
        assert r.status_code == 200
        assert "Continue with Test Account" in r.text
        import re
        m = re.search(r'href="(/auth/login/fake\?req=[^"]+)"', r.text)
        assert m, r.text
        r2 = c.get(m.group(1), follow_redirects=True)
        assert r2.status_code == 200
        assert "500 of 500 free credits left" in r2.text
        assert "ArchiTwin Concept" in r2.text and "ArchiTwin Hub" in r2.text
