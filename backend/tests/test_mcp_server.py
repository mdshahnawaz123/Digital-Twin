import json
import os
import sys
from unittest.mock import patch, MagicMock

# Add project root and backend to sys.path so mcp_server and app can be imported
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
BACKEND_DIR = os.path.join(REPO_ROOT, "backend")
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, BACKEND_DIR)

import mcp_server
from app.config import settings
from app.llm.service import get_llm_provider
from app.llm.openai_provider import OpenAIProvider


def test_mcp_initialize():
    req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2024-11-05", "clientInfo": {"name": "claude-ai", "version": "1.0.0"}}
    }
    resp = mcp_server.handle_request(req)
    assert resp["id"] == 1
    assert resp["result"]["protocolVersion"] == "2024-11-05"
    assert resp["result"]["serverInfo"]["name"] == "masterplan-twin-mcp"
    assert "tools" in resp["result"]["capabilities"]


def test_mcp_tools_list():
    req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    resp = mcp_server.handle_request(req)
    assert resp["id"] == 2
    tools = resp["result"]["tools"]
    tool_names = [t["name"] for t in tools]
    assert len(tools) == len(set(tool_names)) == 18        # 12 of the Hub and 6 of ArchiTwin Concept
    assert "get_project_summary" in tool_names
    assert "get_4d_phasing" in tool_names
    assert "check_authority_compliance" in tool_names
    assert "get_landscape_microclimate" in tool_names
    assert "get_bim_clashes" in tool_names
    assert "query_bim_elements" in tool_names
    assert "spacio_export_context" in tool_names
    assert "spacio_concept_advice" in tool_names
    assert "move_model" in tool_names
    assert "create_issue" in tool_names
    assert "list_ai_changes" in tool_names
    assert "undo_ai_change" in tool_names
    assert {"spacio_list_projects", "spacio_get_project", "spacio_add_building", "spacio_update_building", "spacio_update_brief",
            "spacio_undo_project"} <= set(tool_names)


def test_mcp_tool_descriptions_honest():
    """Ensure no tool description promises figures the backend does not produce."""
    forbidden_terms = ["NFPA", "Al Sa'fat", "RTA", "CapEx", "Green Space Factor"]
    for t in mcp_server.TOOLS:
        desc = t["description"]
        for term in forbidden_terms:
            assert term not in desc, f"Tool '{t['name']}' description contains forbidden term '{term}': {desc}"


def test_mcp_tools_call_4d_phasing():
    mock_proj = {"id": 1, "name": "Twin Project", "is_confidential": False}
    mock_phasing = {
        "project_id": 1,
        "available": False,
        "reason": "Phasing is not invented here. Import the construction programme and use 4D Progress."
    }

    def side_effect(endpoint):
        if endpoint == "/api/projects/1":
            return mock_proj
        if "phasing" in endpoint:
            return mock_phasing
        return {}

    with patch("mcp_server._http_get", side_effect=side_effect):
        req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_4d_phasing", "arguments": {"project_id": 1}}
        }
        resp = mcp_server.handle_request(req)
        assert resp["id"] == 3
        text = resp["result"]["content"][0]["text"]
        parsed = json.loads(text)
        assert parsed["project_id"] == 1
        assert parsed["available"] is False
        assert "not invented here" in parsed["reason"]


def test_mcp_tools_call_authority_compliance_neutral_keys():
    mock_proj = {"id": 1, "name": "Twin Project", "is_confidential": False}
    mock_fire = {"project_id": 1, "available": False, "status": "not_available", "reason": "No escape data"}
    mock_land = {"detail": "No concept package has been imported"}
    mock_clash = {"project_id": 1, "status": "clashes_detected", "total_clashes": 5}

    def side_effect(endpoint):
        if endpoint == "/api/projects/1":
            return mock_proj
        if "fire-egress" in endpoint:
            return mock_fire
        if "landscape" in endpoint:
            return mock_land
        if "clashes" in endpoint:
            return mock_clash
        return {}

    with patch("mcp_server._http_get", side_effect=side_effect):
        req = {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "check_authority_compliance", "arguments": {"project_id": 1}}
        }
        resp = mcp_server.handle_request(req)
        assert resp["id"] == 4
        parsed = json.loads(resp["result"]["content"][0]["text"])
        assert "fire_egress" in parsed
        assert "landscape" in parsed
        assert "clashes" in parsed
        # Verify no made-up keys
        assert "dubai_civil_defence_egress" not in parsed
        assert "al_safat_green_building" not in parsed
        assert parsed["fire_egress"]["status"] == "not_available"


def test_mcp_project_summary_compact_and_honest():
    mock_proj = {
        "id": 1,
        "name": "Tower One Masterplan",
        "origin_crs": "EPSG:3997",
        "origin_easting": 500000.0,
        "origin_northing": 2700000.0,
        "origin_elevation": 12.0,
        "is_confidential": False
    }
    mock_models = [
        {"id": 10, "name": "Tower-Arch.ifc", "discipline": "ARCH", "status": "ready", "version": 1, "element_count": 1200, "warning": None},
        {"id": 11, "name": "Tower-Str.ifc", "discipline": "STR", "status": "ready", "version": 1, "element_count": 800, "warning": None}
    ]
    mock_spaces = {
        "rooms_total_count": 45,
        "rooms_total_area_m2": 3200.5,
        "areas_total_count": 0,
        "areas_total_area_m2": 0.0,
        "by_building": [{"group_key": "Tower 1", "count": 45, "total_area_m2": 3200.5}]
    }
    mock_kpis = {
        "summary": {
            "total_units": 60,
            "sold_units": 40,
            "available_units": 20
        },
        "areas": {
            "total_saleable_area": 4800.0
        }
    }

    def side_effect(endpoint):
        if endpoint == "/api/projects/1":
            return mock_proj
        if "models" in endpoint:
            return mock_models
        if "spaces/dashboard" in endpoint:
            return mock_spaces
        if "kpis" in endpoint:
            return mock_kpis
        return {}

    with patch("mcp_server._http_get", side_effect=side_effect):
        raw_text = mcp_server.execute_tool("get_project_summary", {"project_id": 1, "detail": "summary"})
        size_bytes = len(raw_text.encode("utf-8"))
        assert size_bytes <= 20000, f"Summary payload exceeded 20 KB limit: {size_bytes} bytes"

        data = json.loads(raw_text)
        assert data["project"]["name"] == "Tower One Masterplan"
        assert data["project"]["is_confidential"] is False
        assert data["models"]["total_count"] == 2
        assert data["models"]["by_discipline"]["ARCH"] == 1
        assert data["models"]["by_discipline"]["STR"] == 1
        assert data["buildings"]["building_count"] == 1
        assert data["rooms"]["room_count"] == 45
        assert data["rooms"]["total_room_area_m2"] == 3200.5
        assert data["unit_register"]["total_units"] == 60

        # Verify honest status when backend provides no plot area or GFA area scheme
        assert data["plot_area"]["value_m2"] is None
        assert "not available" in data["plot_area"]["status"]
        assert data["gfa"]["value_m2"] is None
        assert "not available" in data["gfa"]["status"]


def test_mcp_confidential_guard_blocks_every_tool():
    """Confidential project must be refused by EVERY tool with zero data returned."""
    mock_confidential_proj = {
        "id": 99,
        "name": "Secret Project",
        "is_confidential": True
    }

    tools_to_test = [
        ("get_project_summary", {"project_id": 99}),
        ("get_4d_phasing", {"project_id": 99}),
        ("check_authority_compliance", {"project_id": 99}),
        ("get_landscape_microclimate", {"project_id": 99}),
        ("get_bim_clashes", {"project_id": 99}),
        ("query_bim_elements", {"project_id": 99}),
        ("spacio_export_context", {"project_id": 99}),
        ("spacio_concept_advice", {"prompt": "Review secret tower", "project_id": 99}),
    ]

    with patch("mcp_server._http_get", return_value=mock_confidential_proj):
        for tool_name, args in tools_to_test:
            out = mcp_server.execute_tool(tool_name, args)
            data = json.loads(out)
            assert "error" in data, f"Tool {tool_name} did not return error for confidential project"
            assert data["error"] == "confidential project", f"Tool {tool_name} returned wrong error: {data}"
            assert "not sent to AI clients" in data.get("detail", "")
            # Ensure no leaked fields
            assert "project" not in data
            assert "models" not in data
            assert "elements" not in data


def test_mcp_backend_down_no_sqlite_opened(monkeypatch):
    """When backend is unreachable, return clean error without opening sqlite."""
    import sqlite3
    def forbidden_connect(*args, **kwargs):
        raise AssertionError("sqlite3.connect was called! Direct SQLite bypass must be removed.")

    monkeypatch.setattr(sqlite3, "connect", forbidden_connect)

    with patch("urllib.request.urlopen", side_effect=Exception("Connection refused")):
        res = mcp_server._http_get("/api/projects/1")
        assert res.get("error") == "Backend unreachable"
        assert "url" in res


def test_mcp_query_bim_elements_filters_and_limits():
    mock_proj = {"id": 1, "name": "Twin", "is_confidential": False}
    mock_models = [
        {"id": 101, "name": "Arch.ifc", "discipline": "ARCH"},
        {"id": 102, "name": "Str.ifc", "discipline": "STR"},
    ]
    arch_elems = [
        {"id": 1, "global_id": "g1", "ifc_type": "IfcWall", "storey": "Ground"},
        {"id": 2, "global_id": "g2", "ifc_type": "IfcWall", "storey": "Level 01"},
        {"id": 3, "global_id": "g3", "ifc_type": "IfcDoor", "storey": "Ground"},
    ]
    str_elems = [
        {"id": 4, "global_id": "g4", "ifc_type": "IfcColumn", "storey": "Ground"},
        {"id": 5, "global_id": "g5", "ifc_type": "IfcSlab", "storey": "Ground"},
    ]

    def side_effect(endpoint):
        if endpoint == "/api/projects/1":
            return mock_proj
        if endpoint == "/api/projects/1/models":
            return mock_models
        if "/models/101/elements" in endpoint:
            filtered = arch_elems
            if "ifc_type=IfcWall" in endpoint:
                filtered = [e for e in filtered if e["ifc_type"] == "IfcWall"]
            if "storey=Ground" in endpoint:
                filtered = [e for e in filtered if e["storey"] == "Ground"]
            return filtered
        if "/models/102/elements" in endpoint:
            filtered = str_elems
            if "ifc_type=IfcWall" in endpoint:
                filtered = []
            return filtered
        return {}

    with patch("mcp_server._http_get", side_effect=side_effect):
        # 1. Query with discipline filter 'ARCH'
        res_arch = json.loads(mcp_server.execute_tool("query_bim_elements", {"project_id": 1, "discipline": "ARCH"}))
        assert res_arch["total"] == 3
        assert all(e["discipline"] == "ARCH" for e in res_arch["elements"])

        # 2. Query with category filter 'IfcWall' and storey 'Ground'
        res_wall = json.loads(mcp_server.execute_tool("query_bim_elements", {
            "project_id": 1,
            "discipline": "ARCH",
            "category": "IfcWall",
            "storey": "Ground"
        }))
        assert res_wall["total"] == 1
        assert res_wall["elements"][0]["ifc_type"] == "IfcWall"
        assert res_wall["elements"][0]["storey"] == "Ground"

        # 3. Test limit and truncated flag
        res_limit = json.loads(mcp_server.execute_tool("query_bim_elements", {"project_id": 1, "limit": 2}))
        assert res_limit["limit"] == 2
        assert res_limit["returned"] == 2
        assert res_limit["total"] == 5
        assert res_limit["truncated"] is True


def test_local_ai_qwen_configuration(monkeypatch):
    # Test that setting MT_OPENAI_BASE_URL (for Ollama/Qwen/LM Studio) configures the provider
    monkeypatch.setenv("MT_LLM_PROVIDER", "local")
    monkeypatch.setenv("MT_OPENAI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.delenv("MT_LLM_MODEL", raising=False)
    monkeypatch.delenv("MT_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert settings.llm_provider == "local"
    assert settings.openai_base_url == "http://localhost:11434/v1"
    assert settings.openai_model == "qwen2.5-coder"
    assert settings.is_llm_configured is True

    provider = get_llm_provider()
    assert isinstance(provider, OpenAIProvider)
    client = provider._get_client()
    assert str(client.base_url).startswith("http://localhost:11434/v1")


def test_1click_claude_setup(tmp_path, monkeypatch):
    from app.api.llm import setup_claude_mcp, get_mcp_config
    fake_config_file = tmp_path / "Claude" / "claude_desktop_config.json"
    monkeypatch.setattr("app.api.llm._get_claude_desktop_config_path", lambda: fake_config_file)

    res = setup_claude_mcp()
    assert res["success"] is True
    assert fake_config_file.is_file()

    with open(fake_config_file, "r") as f:
        data = json.load(f)
    assert "masterplan-twin" in data["mcpServers"]
    assert "mcp_server.py" in data["mcpServers"]["masterplan-twin"]["args"][0]
    assert data["mcpServers"]["masterplan-twin"]["env"]["SPACIO_API_URL"] == "http://127.0.0.1:8777"

    cfg = get_mcp_config()
    assert "masterplan-twin" in cfg["mcpServers"]


# -----------------------------------------------------------------------------
# T-015: Edit key + Write Tools + AI Changes + Undo test suite
# -----------------------------------------------------------------------------
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from app.main import app
from app.database import get_session_factory
from app.models import (
    ApiToken,
    AuditEntry,
    AIChangeLog,
    Project,
    ModelFile,
    Issue,
    User,
    Organisation,
)
from app.auth import hash_password, create_user_session


def _setup_t015_db():
    db = get_session_factory()()
    org1 = Organisation(name="Firm Alpha")
    org2 = Organisation(name="Firm Beta")
    db.add_all([org1, org2])
    db.commit()

    admin = User(username="admin1", password_hash=hash_password("pw"), role="admin", org_id=org1.id)
    editor = User(username="editor1", password_hash=hash_password("pw"), role="editor", org_id=org1.id)
    viewer = User(username="viewer1", password_hash=hash_password("pw"), role="viewer", org_id=org1.id)
    editor2 = User(username="editor_beta", password_hash=hash_password("pw"), role="editor", org_id=org2.id)
    db.add_all([admin, editor, viewer, editor2])
    db.commit()

    p1 = Project(name="Project Standard", is_confidential=False, org_id=org1.id)
    p2 = Project(name="Project Confidential", is_confidential=True, org_id=org1.id)
    p3 = Project(name="Project Other Firm", is_confidential=False, org_id=org2.id)
    db.add_all([p1, p2, p3])
    db.commit()

    m1 = ModelFile(
        project_id=p1.id,
        name="tower_a",
        filename="tower_a.ifc",
        ifc_path="tower_a.ifc",
        sha256="dummy_sha_tower_a",
        status="ready",
        element_count=10,
        place_x=0.0,
        place_y=0.0,
        place_z=0.0,
        place_rot_deg=0.0,
        georef_source="manual",
    )
    m2 = ModelFile(
        project_id=p2.id,
        name="tower_conf",
        filename="tower_conf.ifc",
        ifc_path="tower_conf.ifc",
        sha256="dummy_sha_tower_conf",
        status="ready",
        element_count=5,
        place_x=0.0,
        place_y=0.0,
        place_z=0.0,
        place_rot_deg=0.0,
    )
    m3 = ModelFile(
        project_id=p3.id,
        name="tower_beta",
        filename="tower_beta.ifc",
        ifc_path="tower_beta.ifc",
        sha256="dummy_sha_tower_beta",
        status="ready",
        element_count=5,
        place_x=0.0,
        place_y=0.0,
        place_z=0.0,
        place_rot_deg=0.0,
    )
    db.add_all([m1, m2, m3])
    db.commit()

    s_admin = create_user_session(db, admin)
    s_editor = create_user_session(db, editor)
    s_viewer = create_user_session(db, viewer)
    s_editor2 = create_user_session(db, editor2)

    s_admin_id = s_admin.id
    s_admin_csrf = s_admin.csrf_token
    s_editor_id = s_editor.id
    s_editor_csrf = s_editor.csrf_token
    s_viewer_id = s_viewer.id
    s_viewer_csrf = s_viewer.csrf_token
    s_editor2_id = s_editor2.id
    s_editor2_csrf = s_editor2.csrf_token

    return {
        "org1_id": org1.id,
        "org2_id": org2.id,
        "p1_id": p1.id,
        "p2_id": p2.id,
        "p3_id": p3.id,
        "m1_id": m1.id,
        "m2_id": m2.id,
        "m3_id": m3.id,
        "s_admin_id": s_admin_id,
        "s_admin_csrf": s_admin_csrf,
        "s_editor_id": s_editor_id,
        "s_editor_csrf": s_editor_csrf,
        "s_viewer_id": s_viewer_id,
        "s_viewer_csrf": s_viewer_csrf,
        "s_editor2_id": s_editor2_id,
        "s_editor2_csrf": s_editor2_csrf,
    }


def test_t015_edit_key_creation_validation(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)

    # 1. Non-admin (editor / viewer) cannot create keys
    c.cookies.set("session_id", data["s_editor_id"])
    r = c.post("/api/api-tokens", json={"label": "k1", "scope": "project:edit", "project_id": data["p1_id"], "days": 30},
               headers={"X-CSRF-Token": data["s_editor_csrf"]})
    assert r.status_code == 403

    # 2. Admin: scope project:edit without project_id -> 400
    c.cookies.set("session_id", data["s_admin_id"])
    r = c.post("/api/api-tokens", json={"label": "k1", "scope": "project:edit", "days": 30},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    assert r.status_code == 400
    assert "project_id required" in r.text

    # 3. Admin: scope project:edit without expiry or days > 90 -> 400
    r = c.post("/api/api-tokens", json={"label": "k1", "scope": "project:edit", "project_id": data["p1_id"]},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    assert r.status_code == 400

    r = c.post("/api/api-tokens", json={"label": "k1", "scope": "project:edit", "project_id": data["p1_id"], "days": 120},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    assert r.status_code == 400

    # 4. Admin: scope project:edit on confidential project -> 400
    r = c.post("/api/api-tokens", json={"label": "k1", "scope": "project:edit", "project_id": data["p2_id"], "days": 30},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    assert r.status_code == 400
    assert "confidential" in r.text.lower()

    # 5. Admin: valid creation -> 201, token shown once, scope is project:edit
    r = c.post("/api/api-tokens", json={"label": "ai_agent_key", "scope": "project:edit", "project_id": data["p1_id"], "days": 30},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    assert r.status_code == 201
    res = r.json()
    assert res["scope"] == "project:edit"
    assert res["project_id"] == data["p1_id"]
    assert "token" in res
    assert len(res["token"]) > 20


def test_t015_edit_key_moves_model_and_audit(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)

    # Admin creates valid edit key for Project 1
    c.cookies.set("session_id", data["s_admin_id"])
    r = c.post("/api/api-tokens", json={"label": "Claude-Editor", "scope": "project:edit", "project_id": data["p1_id"], "days": 30},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    token = r.json()["token"]

    # 1. Move model in its project using edit key (no session cookie)
    client_mcp = TestClient(app)
    r_move = client_mcp.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 10.5, "place_y": 20.0, "place_z": 5.0, "place_rot_deg": 45.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_move.status_code == 200
    moved = r_move.json()
    assert moved["place_x"] == 10.5
    assert moved["place_rot_deg"] == 45.0

    # Verify AIChangeLog record
    db = get_session_factory()()
    change = db.query(AIChangeLog).filter(AIChangeLog.project_id == data["p1_id"]).order_by(AIChangeLog.id.desc()).first()
    assert change is not None
    assert change.kind == "model_placement"
    assert change.object_id == str(data["m1_id"])
    assert json.loads(change.after_json)["place_x"] == 10.5

    # Verify AuditEntry: username="api-key:Claude-Editor", object_ids contains model_id=...
    audit_entry = db.query(AuditEntry).filter(AuditEntry.project_id == data["p1_id"], AuditEntry.method == "PATCH").order_by(AuditEntry.id.desc()).first()
    assert audit_entry is not None
    assert audit_entry.username == "api-key:Claude-Editor"
    assert f"model_id={data['m1_id']}" in audit_entry.object_ids

    # 2. Same key on another project's model -> 404
    r_other = client_mcp.patch(
        f"/api/models/{data['m3_id']}/placement",
        json={"place_x": 1.0, "place_y": 1.0, "place_z": 0.0, "place_rot_deg": 0.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_other.status_code == 404

    # 3. Key on confidential project -> refused
    r_conf = client_mcp.patch(
        f"/api/models/{data['m2_id']}/placement",
        json={"place_x": 1.0, "place_y": 1.0, "place_z": 0.0, "place_rot_deg": 0.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_conf.status_code in (403, 404)

    # 4. Read key (models:read) on placement write route -> 403
    r_read_token = c.post("/api/api-tokens", json={"label": "reader", "scope": "models:read", "project_id": data["p1_id"], "days": 30},
                          headers={"X-CSRF-Token": data["s_admin_csrf"]})
    read_tok = r_read_token.json()["token"]
    r_refused_read = client_mcp.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 99.0, "place_y": 0.0, "place_z": 0.0, "place_rot_deg": 0.0},
        headers={"Authorization": f"Bearer {read_tok}"}
    )
    assert r_refused_read.status_code == 403

    # 5. Revoked edit key -> 401
    tok_row = db.query(ApiToken).filter(ApiToken.label == "Claude-Editor").first()
    tok_row.revoked_at = datetime.utcnow()
    db.commit()
    r_revoked = client_mcp.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 99.0, "place_y": 0.0, "place_z": 0.0, "place_rot_deg": 0.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_revoked.status_code == 401
    assert "revoked" in r_revoked.text.lower()


def test_t015_edit_key_refused_on_other_write_routes(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)
    c.cookies.set("session_id", data["s_admin_id"])
    r = c.post("/api/api-tokens", json={"label": "WriteGuardKey", "scope": "project:edit", "project_id": data["p1_id"], "days": 10},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    token = r.json()["token"]

    client = TestClient(app)
    auth_header = {"Authorization": f"Bearer {token}"}

    # Sample 5 other write routes that must refuse edit key (401/403)
    # 1. DELETE /api/models/{id}
    assert client.delete(f"/api/models/{data['m1_id']}", headers=auth_header).status_code in (401, 403)
    # 2. POST /api/models/upload
    assert client.post("/api/models/upload", headers=auth_header).status_code in (401, 403, 422)
    # 3. POST /api/users
    assert client.post("/api/users", json={"username": "hacker", "role": "admin"}, headers=auth_header).status_code in (401, 403)
    # 4. DELETE /api/projects/{id}
    assert client.delete(f"/api/projects/{data['p1_id']}", headers=auth_header).status_code in (401, 403)
    # 5. POST /api/projects/{id}/checks/run
    assert client.post(f"/api/projects/{data['p1_id']}/checks/run", headers=auth_header).status_code in (401, 403)
    # 6. DELETE /api/issues/1
    assert client.delete("/api/issues/1", headers=auth_header).status_code in (401, 403)


def test_t015_issue_creation_and_undo(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)
    c.cookies.set("session_id", data["s_admin_id"])
    r = c.post("/api/api-tokens", json={"label": "IssueKey", "scope": "project:edit", "project_id": data["p1_id"], "days": 10},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    token = r.json()["token"]

    client = TestClient(app)
    # 1. Create issue via edit key
    r_iss = client.post(
        f"/api/projects/{data['p1_id']}/issues",
        json={"title": "AI Clash Notice", "description": "Clash between pipe and beam", "priority": "high"},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_iss.status_code == 201
    issue_data = r_iss.json()
    assert issue_data["title"] == "AI Clash Notice"
    assert issue_data["creation_author"] == "api-key:IssueKey"
    issue_id = issue_data["id"]
    change_id = issue_data["change_id"]

    # 2. Undo issue creation
    r_undo = client.post(
        f"/api/projects/{data['p1_id']}/ai-changes/{change_id}/undo",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_undo.status_code == 200

    # 3. Assert issue is closed with note, NOT deleted
    db = get_session_factory()()
    issue_in_db = db.get(Issue, issue_id)
    assert issue_in_db is not None
    assert issue_in_db.status == "closed"
    assert "undo of AI change" in issue_in_db.description


def test_t015_placement_undo_and_conflict(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)
    c.cookies.set("session_id", data["s_admin_id"])
    r = c.post("/api/api-tokens", json={"label": "MoveUndoKey", "scope": "project:edit", "project_id": data["p1_id"], "days": 10},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    token = r.json()["token"]

    client = TestClient(app)

    # 1. AI key moves model from (0,0,0) to (10, 20, 5)
    r1 = client.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 10.0, "place_y": 20.0, "place_z": 5.0, "place_rot_deg": 30.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r1.status_code == 200
    change_id = r1.json()["change_id"]

    # 2. Manual change by session user to (15, 25, 5)
    c.cookies.set("session_id", data["s_editor_id"])
    r_manual = c.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 15.0, "place_y": 25.0, "place_z": 5.0, "place_rot_deg": 30.0},
        headers={"X-CSRF-Token": data["s_editor_csrf"]}
    )
    assert r_manual.status_code == 200

    # 3. Undo requested for earlier AI change -> 409 Conflict ("changed since")
    r_conflict = client.post(
        f"/api/projects/{data['p1_id']}/ai-changes/{change_id}/undo",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_conflict.status_code == 409
    assert "changed since" in r_conflict.text.lower()

    # 4. AI key makes a fresh move to (100, 200, 0)
    r2 = client.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 100.0, "place_y": 200.0, "place_z": 0.0, "place_rot_deg": 0.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    new_cid = r2.json()["change_id"]

    # 5. Undo restores to (15, 25, 5)
    r_undo = client.post(
        f"/api/projects/{data['p1_id']}/ai-changes/{new_cid}/undo",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r_undo.status_code == 200

    db = get_session_factory()()
    m = db.get(ModelFile, data["m1_id"])
    assert abs(m.place_x - 15.0) < 1e-4
    assert abs(m.place_y - 25.0) < 1e-4


def test_t015_placement_firm_isolation_for_sessions(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)

    # Session in Firm Beta (org2) attempts to update placement of Model 1 (belonging to Firm Alpha) -> 404
    c.cookies.set("session_id", data["s_editor2_id"])
    r = c.patch(
        f"/api/models/{data['m1_id']}/placement",
        json={"place_x": 1.0, "place_y": 1.0, "place_z": 1.0, "place_rot_deg": 0.0},
        headers={"X-CSRF-Token": data["s_editor2_csrf"]}
    )
    assert r.status_code == 404


def test_t015_mcp_write_tools_execution(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    data = _setup_t015_db()
    c = TestClient(app)
    c.cookies.set("session_id", data["s_admin_id"])
    r = c.post("/api/api-tokens", json={"label": "McpWriteKey", "scope": "project:edit", "project_id": data["p1_id"], "days": 10},
               headers={"X-CSRF-Token": data["s_admin_csrf"]})
    token = r.json()["token"]

    # Point mcp_server's MT_API_TOKEN to the created key
    monkeypatch.setattr(mcp_server, "MT_API_TOKEN", token)

    # Direct client for MCP requests
    test_client = TestClient(app)
    def fake_request(method, endpoint, payload=None, timeout=30):
        headers = {"Authorization": f"Bearer {token}"}
        if method == "GET":
            res = test_client.get(endpoint, headers=headers)
        elif method == "POST":
            res = test_client.post(endpoint, json=payload or {}, headers=headers)
        elif method == "PATCH":
            res = test_client.patch(endpoint, json=payload or {}, headers=headers)
        else:
            res = test_client.delete(endpoint, headers=headers)
        try:
            return res.json()
        except Exception:
            return {"status_code": res.status_code, "text": res.text}

    monkeypatch.setattr(mcp_server, "_http_request", fake_request)
    monkeypatch.setattr(mcp_server, "_http_get", lambda ep, timeout=30: fake_request("GET", ep, timeout=timeout))

    # 1. move_model absolute
    res_abs = json.loads(mcp_server.execute_tool("move_model", {
        "project_id": data["p1_id"],
        "model_id": data["m1_id"],
        "x": 30.0,
        "y": 40.0,
        "z": 0.0,
        "rotation_deg": 90.0,
    }))
    assert res_abs.get("ok") is True
    assert res_abs["after"]["place_x"] == 30.0

    # 2. move_model relative
    res_rel = json.loads(mcp_server.execute_tool("move_model", {
        "project_id": data["p1_id"],
        "model_id": data["m1_id"],
        "dx": 5.0,
        "dy": -10.0,
        "dz": 2.0,
        "drotation_deg": 15.0,
    }))
    assert res_rel.get("ok") is True
    assert res_rel["after"]["place_x"] == 35.0
    assert res_rel["after"]["place_y"] == 30.0
    assert res_rel["after"]["place_rot_deg"] == 105.0

    # 3. create_issue
    res_iss = json.loads(mcp_server.execute_tool("create_issue", {
        "project_id": data["p1_id"],
        "title": "Coordination clearance alert",
        "priority": "critical",
    }))
    assert res_iss.get("ok") is True
    assert res_iss["title"] == "Coordination clearance alert"
    cid = res_iss["change_id"]

    # 4. list_ai_changes
    changes = json.loads(mcp_server.execute_tool("list_ai_changes", {"project_id": data["p1_id"]}))
    assert isinstance(changes, list)
    assert len(changes) >= 3

    # 5. undo_ai_change
    res_undo = json.loads(mcp_server.execute_tool("undo_ai_change", {
        "project_id": data["p1_id"],
        "change_id": cid,
    }))
    assert res_undo.get("ok") is True
