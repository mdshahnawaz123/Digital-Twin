import socket

from fastapi.testclient import TestClient

import app.api.design_options as design_options
from app.main import app

client = TestClient(app)


def test_design_studio_config_is_env_only_and_normalised(monkeypatch):
    monkeypatch.setenv("MT_DESIGN_STUDIO_URL", "http://127.0.0.1:9999")
    response = client.get("/api/design-options/config")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["enabled"] is True
    assert data["name"] == "REA Spacio"
    assert data["url"] == "http://127.0.0.1:9999/"
    assert data["health_url"] == "http://127.0.0.1:9999/api/health"
    assert data["error"] is None


def test_design_studio_rejects_unsafe_or_malformed_urls(monkeypatch):
    for raw in ("file:///C:/secret", "http://user:pass@127.0.0.1:8777/", "not-a-url"):
        monkeypatch.setenv("MT_DESIGN_STUDIO_URL", raw)
        response = client.get("/api/design-options/config")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["enabled"] is False
        assert data["url"] == ""
        assert data["error"]


def test_design_studio_status_reports_probe_result(monkeypatch):
    monkeypatch.setenv("MT_DESIGN_STUDIO_URL", "http://127.0.0.1:8777/")
    monkeypatch.setattr(
        design_options,
        "_probe_studio",
        lambda health_url: {
            "reachable": True,
            "latency_ms": 12.5,
            "status_code": 200,
            "detail": "",
        },
    )
    response = client.get("/api/design-options/status")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["reachable"] is True
    assert data["latency_ms"] == 12.5
    assert data["health_url"] == "http://127.0.0.1:8777/api/health"


def test_design_studio_status_rejects_public_host(monkeypatch):
    def _fail_urlopen(*args, **kwargs):
        raise AssertionError("request made")

    monkeypatch.setattr(design_options, "urlopen", _fail_urlopen)
    for raw in ("http://example.com:8777/", "http://8.8.8.8:8777/", "https://1.1.1.1/api"):
        monkeypatch.setenv("MT_DESIGN_STUDIO_URL", raw)
        response = client.get("/api/design-options/status")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["reachable"] is False
        assert "use localhost or an IP address of this computer / the office network" in (data.get("detail") or "")


def test_design_studio_status_rejects_hostname_without_dns(monkeypatch):
    def _fail_dns(*args, **kwargs):
        raise AssertionError("DNS lookup attempted")

    monkeypatch.setattr(socket, "getaddrinfo", _fail_dns)

    def _fail_urlopen(*args, **kwargs):
        raise AssertionError("request made")

    monkeypatch.setattr(design_options, "urlopen", _fail_urlopen)

    monkeypatch.setenv("MT_DESIGN_STUDIO_URL", "http://studio.local:8777/")
    response = client.get("/api/design-options/status")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["reachable"] is False
    assert "use localhost or an IP address of this computer / the office network" in (data.get("detail") or "")
