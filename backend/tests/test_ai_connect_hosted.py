"""The 1-click AI connector changes the AI settings for the whole server and writes files on it.
It is a desktop-version option: refused on the shared web version (MT_HOSTED=1), admin-only
otherwise (see test_role_matrix), and a local engine address must be on this computer."""
import pytest
from fastapi.testclient import TestClient

from app.main import app

LLM_ENV = ("MT_LLM_PROVIDER", "MT_OPENAI_BASE_URL", "MT_LLM_MODEL", "MT_OPENAI_API_KEY",
           "MT_ANTHROPIC_API_KEY", "MT_GOOGLE_API_KEY")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "false")
    for name in LLM_ENV:  # snapshot: whatever the endpoints write is put back after the test
        monkeypatch.setenv(name, "unchanged")
    return TestClient(app)


@pytest.mark.parametrize("path,body", [
    ("/api/llm/connect-local", {"model": "qwen2.5-coder"}),
    ("/api/llm/connect-cloud", {"provider": "openai", "api_key": "sk-test-not-real"}),
    ("/api/llm/setup-claude-mcp", None),
])
def test_web_version_refuses_server_wide_ai_changes(client, monkeypatch, path, body):
    import os
    monkeypatch.setenv("MT_HOSTED", "1")
    res = client.post(path, json=body) if body is not None else client.post(path)
    assert res.status_code == 403, res.text
    assert "desktop version" in res.json()["detail"]
    assert os.environ["MT_LLM_PROVIDER"] == "unchanged"
    assert os.environ["MT_OPENAI_API_KEY"] == "unchanged"


def test_web_version_hides_local_discovery_and_config(client, monkeypatch):
    monkeypatch.setenv("MT_HOSTED", "1")
    res = client.get("/api/llm/providers")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["hosted"] is True
    assert "local_ollama" not in data and "claude_desktop" not in data
    assert client.get("/api/llm/mcp-config").status_code == 403


def test_desktop_providers_say_not_hosted(client, monkeypatch):
    monkeypatch.delenv("MT_HOSTED", raising=False)
    data = client.get("/api/llm/providers").json()
    assert data["hosted"] is False
    assert "local_ollama" in data


@pytest.mark.parametrize("url", [
    "http://10.0.0.5:11434/v1",
    "http://169.254.169.254/latest",
    "https://example.com/v1",
    "file:///etc/passwd",
    "http://localhost.example.com/v1",
])
def test_local_engine_address_must_be_this_computer(client, monkeypatch, url):
    import os
    monkeypatch.delenv("MT_HOSTED", raising=False)
    res = client.post("/api/llm/connect-local", json={"base_url": url})
    assert res.status_code == 400, res.text
    assert os.environ["MT_OPENAI_BASE_URL"] == "unchanged"


@pytest.mark.parametrize("url", ["http://localhost:11434/v1", "http://127.0.0.1:1234/v1", "http://[::1]:11434/v1"])
def test_loopback_engine_addresses_are_accepted(client, monkeypatch, url):
    import os
    monkeypatch.delenv("MT_HOSTED", raising=False)
    res = client.post("/api/llm/connect-local", json={"base_url": url})
    assert res.status_code == 200, res.text
    assert os.environ["MT_OPENAI_BASE_URL"] == url
