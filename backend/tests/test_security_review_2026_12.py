"""Security review 2026-12-08 of API keys and the MCP server: keys belong to a firm, a session cookie keeps CSRF
even with a Bearer header, and the MCP server talks only to this machine."""
import importlib
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from tests.test_f2_firms import _client, two_firms  # noqa: F401  (fixture)


def _key(c, h, **body):
    return c.post("/api/api-tokens", headers=h, json={"label": "k", **body})


def test_admin_cannot_key_another_firms_project(two_firms):
    a, b = two_firms["A"], two_firms["B"]
    ca, ha = _client(a["users"]["admin"])
    r = _key(ca, ha, scope="project:edit", project_id=b["project"], days=7)
    assert r.status_code == 404, r.text  # firm B's project does not exist for firm A
    r = _key(ca, ha, scope="project:edit", project_id=a["project"], days=7)
    assert r.status_code == 201
    # firm B's admin neither lists nor revokes firm A's key
    cb, hb = _client(b["users"]["admin"])
    assert all(t["id"] != r.json()["id"] for t in cb.get("/api/api-tokens").json())
    assert cb.delete(f"/api/api-tokens/{r.json()['id']}", headers=hb).status_code == 404
    assert any(t["id"] == r.json()["id"] for t in ca.get("/api/api-tokens").json())


def test_firm_wide_read_key_stays_in_its_firm(two_firms):
    a, b = two_firms["A"], two_firms["B"]
    ca, ha = _client(a["users"]["admin"])
    raw = _key(ca, ha, scope="models:read").json()["token"]
    k = TestClient(app)
    hk = {"Authorization": f"Bearer {raw}"}
    ids = {m["id"] for m in k.get("/api/bridge/models", headers=hk).json()}
    assert a["model"] in ids and b["model"] not in ids
    assert k.get(f"/api/bridge/models/{b['model']}/concept-outline", headers=hk).status_code == 404
    assert k.get(f"/api/projects/{b['project']}/ai-changes", headers=hk).status_code == 404
    assert k.get(f"/api/projects/{a['project']}/ai-changes", headers=hk).status_code == 200


def test_session_cookie_with_bearer_header_still_needs_csrf(two_firms):
    a = two_firms["A"]
    c, h = _client(a["users"]["editor"])
    body = {"title": "csrf probe"}
    r = c.post(f"/api/projects/{a['project']}/viewpoints", headers={"Authorization": "Bearer whatever"},
               json={"name": "v", "camera_position": {"x": 0, "y": 0, "z": 0}, "camera_target": {"x": 1, "y": 0, "z": 0}})
    assert r.status_code in (401, 403), r.text
    assert c.post(f"/api/projects/{a['project']}/issues", headers={**h}, json=body).status_code == 201


def test_mcp_server_refuses_non_local_addresses(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setenv("MT_API_URL", "http://203.0.113.5:8810")
    monkeypatch.setenv("SPACIO_API_URL", "https://example.com")
    sys.modules.pop("mcp_server", None)
    m = importlib.import_module("mcp_server")
    try:
        assert m.MT_API_URL == "http://127.0.0.1:8810" and m.SPACIO_API_URL == "http://127.0.0.1:8777"
        assert m.loopback_url("http://localhost:9000/", "http://127.0.0.1:1") == "http://localhost:9000"
        assert m.loopback_url("http://[::1]:11434/v1", "http://127.0.0.1:1") == "http://[::1]:11434/v1"
        assert m.loopback_url("http://127.0.0.1.evil.com/", "http://127.0.0.1:1") == "http://127.0.0.1:1"
        assert m.loopback_url("ftp://127.0.0.1/", "http://127.0.0.1:1") == "http://127.0.0.1:1"
    finally:
        sys.modules.pop("mcp_server", None)
