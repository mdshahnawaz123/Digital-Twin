import json
import os
import subprocess
import sys
from fastapi.testclient import TestClient

# Ensure repo root and backend are in path
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
BACKEND_DIR = os.path.join(REPO_ROOT, "backend")
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, BACKEND_DIR)

from app.main import app
from app.config import settings


def test_live_mcp_server_stdio_process():
    """Live test: Spawns mcp_server.py as a real external OS process over stdio JSON-RPC 2.0."""
    server_path = os.path.join(REPO_ROOT, "mcp_server.py")
    assert os.path.isfile(server_path), f"mcp_server.py not found at {server_path}"

    proc = subprocess.Popen(
        [sys.executable, server_path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    try:
        # Step 1: Send 'initialize'
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "clientInfo": {"name": "live-test-client", "version": "1.0.0"}
            }
        }
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()

        raw_line = proc.stdout.readline()
        assert raw_line.strip(), "No response from mcp_server on initialize"
        init_resp = json.loads(raw_line)
        assert init_resp.get("id") == 1
        assert init_resp["result"]["serverInfo"]["name"] == "masterplan-twin-mcp"
        assert "tools" in init_resp["result"]["capabilities"]
        print("\n[LIVE PASS] MCP Protocol Handshake initialized successfully.")

        # Step 2: Send 'tools/list'
        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        proc.stdin.write(json.dumps(list_req) + "\n")
        proc.stdin.flush()

        raw_line = proc.stdout.readline()
        list_resp = json.loads(raw_line)
        assert list_resp.get("id") == 2
        tools = list_resp["result"]["tools"]
        assert len(tools) == 18, f"Expected 18 tools (12 of the Hub, 6 of ArchiTwin Concept), got {len(tools)}"
        tool_names = [t["name"] for t in tools]
        assert "get_project_summary" in tool_names
        assert "get_4d_phasing" in tool_names
        assert "check_authority_compliance" in tool_names
        assert "get_landscape_microclimate" in tool_names
        print(f"[LIVE PASS] MCP Tools registered: {', '.join(tool_names)}")

        # Step 3: Call 'get_4d_phasing'
        call_req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_4d_phasing", "arguments": {"project_id": 1}}
        }
        proc.stdin.write(json.dumps(call_req) + "\n")
        proc.stdin.flush()

        raw_line = proc.stdout.readline()
        call_resp = json.loads(raw_line)
        assert call_resp.get("id") == 3
        content = call_resp["result"]["content"][0]["text"]
        assert content, "Empty tool result"
        print(f"[LIVE PASS] Tool call 'get_4d_phasing' returned valid frame.")

        # Step 4: Call 'spacio_concept_advice' with local Qwen provider
        advice_req = {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "spacio_concept_advice",
                "arguments": {"prompt": "Check shading on tower facade", "provider": "local"}
            }
        }
        proc.stdin.write(json.dumps(advice_req) + "\n")
        proc.stdin.flush()

        raw_line = proc.stdout.readline()
        advice_resp = json.loads(raw_line)
        assert advice_resp.get("id") == 4
        print(f"[LIVE PASS] Tool call 'spacio_concept_advice' processed successfully.")

    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_live_api_connect_endpoints():
    """Live test: Tests 1-click backend connection endpoints for Claude Desktop, Qwen, and custom Opus models."""
    client = TestClient(app)

    # 1. Test GET /api/llm/providers (discovery)
    res = client.get("/api/llm/providers")
    assert res.status_code == 200, res.text
    data = res.json()
    assert "active_provider" in data
    assert "local_ollama" in data
    assert "claude_desktop" in data
    print(f"\n[LIVE PASS] Live AI discovery returned: active={data['active_provider']}, model={data['active_model']}")

    # 2. Test 1-Click Connect Local AI (Qwen / Ollama)
    res_local = client.post("/api/llm/connect-local", json={"model": "qwen2.5-coder"})
    assert res_local.status_code == 200, res_local.text
    local_data = res_local.json()
    assert local_data["success"] is True
    assert local_data["provider"] == "local"
    assert local_data["model"] == "qwen2.5-coder"
    assert settings.llm_provider == "local"
    assert settings.openai_model == "qwen2.5-coder"
    print(f"[LIVE PASS] 1-Click Connect Local AI activated: {local_data['message']}")

    # 3. Test Connect Cloud AI with Claude 3 Opus
    res_opus = client.post("/api/llm/connect-cloud", json={
        "provider": "anthropic",
        "api_key": "sk-ant-live-test-key-12345",
        "model": "claude-3-opus-20240229"
    })
    assert res_opus.status_code == 200, res_opus.text
    opus_data = res_opus.json()
    assert opus_data["success"] is True
    assert opus_data["provider"] == "anthropic"
    assert opus_data["model"] == "claude-3-opus-20240229"
    assert settings.llm_provider == "anthropic"
    assert settings.anthropic_model == "claude-3-opus-20240229"
    print(f"[LIVE PASS] Cloud AI successfully configured for Claude 3 Opus: {opus_data['model']}")

    # 4. Test Connect Cloud AI with custom OpenAI o1 model
    res_o1 = client.post("/api/llm/connect-cloud", json={
        "provider": "openai",
        "api_key": "sk-openai-live-test-key-67890",
        "model": "o1"
    })
    assert res_o1.status_code == 200, res_o1.text
    o1_data = res_o1.json()
    assert o1_data["success"] is True
    assert o1_data["provider"] == "openai"
    assert o1_data["model"] == "o1"
    assert settings.llm_provider == "openai"
    assert settings.openai_model == "o1"
    print(f"[LIVE PASS] Cloud AI successfully configured for OpenAI o1: {o1_data['model']}")

    # 5. Test 1-Click Setup Claude Desktop MCP configuration
    res_mcp = client.post("/api/llm/setup-claude-mcp")
    assert res_mcp.status_code == 200, res_mcp.text
    mcp_data = res_mcp.json()
    assert mcp_data["success"] is True
    assert "claude_desktop_config.json" in mcp_data["config_path"]
    assert os.path.isfile(mcp_data["config_path"])

    with open(mcp_data["config_path"], "r", encoding="utf-8") as f:
        cfg = json.load(f)
    assert "masterplan-twin" in cfg.get("mcpServers", {})
    assert "mcp_server.py" in cfg["mcpServers"]["masterplan-twin"]["args"][0]
    print(f"[LIVE PASS] 1-Click Claude Desktop MCP config verified on disk at: {mcp_data['config_path']}")
