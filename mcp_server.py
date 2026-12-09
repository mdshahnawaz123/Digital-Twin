#!/usr/bin/env python3
"""Masterplan Twin & REA Spacio — Model Context Protocol (MCP) Server.

Enables Claude AI (Claude Desktop, Claude Code), ChatGPT / Codex, Cursor,
and Local AI (Qwen, DeepSeek via Ollama) to inspect and query
3D BIM models, spatial statistics, clashes, and concept context.

Specification: Model Context Protocol (MCP) JSON-RPC 2.0 stdio transport.
"""

import json
import os
import sys
import urllib.request
import urllib.error
from typing import Any, Dict, List, Optional

# Configuration
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def loopback_url(value: str, default: str) -> str:
    """Masterplan Twin runs on this PC only: an address that is not this machine is refused (the key would be sent
    there in clear text). Falls back to the default address and says so on stderr."""
    from urllib.parse import urlparse

    v = (value or default).strip().rstrip("/")
    try:
        u = urlparse(v)
        ok = u.scheme in ("http", "https") and (u.hostname or "") in LOOPBACK_HOSTS
    except ValueError:
        ok = False
    if not ok:
        sys.stderr.write(f"[masterplan-twin mcp] refusing non-local address {v!r}; using {default}\n")
        return default.rstrip("/")
    return v


MT_API_URL = loopback_url(os.environ.get("MT_API_URL", ""), "http://127.0.0.1:8810")
if "8000" in MT_API_URL:
    MT_API_URL = "http://127.0.0.1:8810"
MT_API_TOKEN = os.environ.get("MT_API_TOKEN", "")
SPACIO_API_URL = loopback_url(os.environ.get("SPACIO_API_URL", ""), "http://127.0.0.1:8777")

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "get_project_summary",
        "description": "Get high-level spatial statistics: project CRS and origin, loaded models and per-discipline counts, building and room totals, and unit register metrics if available.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "The unique ID of the masterplan project (e.g. 1)"},
                "detail": {
                    "type": "string",
                    "enum": ["summary", "full"],
                    "default": "summary",
                    "description": "Level of detail: 'summary' (<= 20 KB overview) or 'full' (capped at 200 KB)"
                }
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "get_4d_phasing",
        "description": "Inspect 4D construction phasing timeline and progress (passes through programme availability from backend).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "check_authority_compliance",
        "description": "Check project compliance screening data including fire egress status, imported concept landscape metrics, and inter-discipline clashes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "get_landscape_microclimate",
        "description": "Retrieve landscape and microclimate metrics imported from concept design packages (if available).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "get_bim_clashes",
        "description": "Inspect inter-discipline geometric clashes and headroom clearance warnings.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "query_bim_elements",
        "description": "Query spatial BIM elements (walls, slabs, columns, spaces) by discipline, storey, or IFC category with pagination.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"},
                "discipline": {"type": "string", "description": "Optional discipline filter (e.g. 'ARCH', 'STR', 'MEP')"},
                "storey": {"type": "string", "description": "Optional storey filter (e.g. 'Ground', 'Level 01')"},
                "category": {"type": "string", "description": "Optional IFC category (e.g. 'IfcWall', 'IfcSlab')"},
                "limit": {"type": "integer", "default": 200, "description": "Maximum elements to return (default 200, max 2000)"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "spacio_export_context",
        "description": "Export real 3D surrounding building footprints and site georeference from Masterplan Twin for REA Spacio concept design.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "spacio_concept_advice",
        "description": "Request architectural concept advice from local AI (Qwen/Ollama) or configured cloud provider.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Architectural question or design brief to evaluate"},
                "provider": {"type": "string", "enum": ["local", "claude", "openai"], "default": "local", "description": "AI provider (defaults to 'local' Qwen via Ollama)"},
                "project_id": {"type": "integer", "description": "Optional Project ID (confidentiality checked if provided)"}
            },
            "required": ["prompt"]
        }
    },
    {
        "name": "move_model",
        "description": "Move and/or rotate a model in the live project. Changes the live project placement. Requires MT_API_TOKEN with 'project:edit' scope.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"},
                "model_id": {"type": "integer", "description": "Model ID to move/rotate"},
                "x": {"type": "number", "description": "Absolute X coordinate (metres)"},
                "y": {"type": "number", "description": "Absolute Y coordinate (metres)"},
                "z": {"type": "number", "description": "Absolute Z coordinate (metres)"},
                "rotation_deg": {"type": "number", "description": "Absolute rotation in degrees"},
                "dx": {"type": "number", "description": "Relative shift in X (metres)"},
                "dy": {"type": "number", "description": "Relative shift in Y (metres)"},
                "dz": {"type": "number", "description": "Relative shift in Z (metres)"},
                "drotation_deg": {"type": "number", "description": "Relative rotation change in degrees"}
            },
            "required": ["project_id", "model_id"]
        }
    },
    {
        "name": "create_issue",
        "description": "Create a coordination issue or snag in the live project. Modifies the live project. Requires MT_API_TOKEN with 'project:edit' scope.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"},
                "title": {"type": "string", "description": "Issue title"},
                "description": {"type": "string", "description": "Issue description or observations"},
                "element_global_id": {"type": "string", "description": "Optional IFC element GUID to attach issue to"},
                "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"], "default": "normal", "description": "Issue priority"},
                "assignee": {"type": "string", "description": "Optional assignee name"}
            },
            "required": ["project_id", "title"]
        }
    },
    {
        "name": "list_ai_changes",
        "description": "List changes made by AI keys in this project, newest first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"},
                "limit": {"type": "integer", "default": 50, "description": "Maximum changes to return (default 50)"}
            },
            "required": ["project_id"]
        }
    },
    {
        "name": "undo_ai_change",
        "description": "Undo a change made by an AI key (restores placement if unchanged since, or closes issue with note). Requires MT_API_TOKEN with 'project:edit' scope.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer", "description": "Project ID"},
                "change_id": {"type": "integer", "description": "ID of the AI change to undo"}
            },
            "required": ["project_id", "change_id"]
        }
    }
]


def _http_request(method: str, endpoint: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 30) -> Dict[str, Any]:
    """Execute HTTP request to Masterplan Twin backend with loopback safety and clean JSON responses."""
    url = f"{MT_API_URL}{endpoint}"
    headers = {"Accept": "application/json"}
    if MT_API_TOKEN:
        headers["Authorization"] = f"Bearer {MT_API_TOKEN}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_data = resp.read().decode("utf-8")
            return json.loads(resp_data)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        try:
            return json.loads(err_body)
        except Exception:
            return {"error": f"HTTP {e.code}: {e.reason}", "detail": err_body[:200], "url": url}
    except Exception as e:
        return {
            "error": "Backend unreachable",
            "detail": f"Could not connect to Masterplan Twin backend at {MT_API_URL}: {e}",
            "url": MT_API_URL
        }


def _http_get(endpoint: str, timeout: int = 30) -> Dict[str, Any]:
    """Execute HTTP GET request to Masterplan Twin backend."""
    return _http_request("GET", endpoint, timeout=timeout)


def execute_tool(name: str, args: Dict[str, Any]) -> str:
    pid = args.get("project_id")
    if pid is not None:
        try:
            pid = int(pid)
        except (ValueError, TypeError):
            return json.dumps({"error": "invalid project_id", "detail": "project_id must be an integer"}, indent=2)

        # Confidential Guard: Check project before returning any data
        proj = _http_get(f"/api/projects/{pid}")
        if "error" in proj:
            return json.dumps(proj, indent=2)
        if proj.get("is_confidential") is True:
            return json.dumps({"error": "confidential project", "detail": "not sent to AI clients"}, indent=2)
    else:
        proj = None

    if name == "get_project_summary":
        detail = args.get("detail", "summary")
        # proj is already validated and confidential check passed
        models_res = _http_get(f"/api/projects/{pid}/models")
        if isinstance(models_res, list):
            model_count = len(models_res)
            disc_counts: Dict[str, int] = {}
            models_list = []
            for m in models_res:
                d = (m.get("discipline") or "UNSPECIFIED").upper()
                disc_counts[d] = disc_counts.get(d, 0) + 1
                models_list.append({
                    "id": m.get("id"),
                    "name": m.get("name"),
                    "discipline": m.get("discipline"),
                    "status": m.get("status"),
                    "version": m.get("version"),
                    "element_count": m.get("element_count"),
                    "warning": m.get("warning")
                })
        else:
            model_count = 0
            disc_counts = {}
            models_list = []

        spaces_res = _http_get(f"/api/projects/{pid}/spaces/dashboard")
        if isinstance(spaces_res, dict) and "error" not in spaces_res:
            room_count = spaces_res.get("rooms_total_count", 0)
            total_room_area = spaces_res.get("rooms_total_area_m2", 0.0)
            by_bldg_raw = spaces_res.get("by_building", [])
            by_bldg = [
                {"building": b.get("group_key"), "count": b.get("count"), "area_m2": b.get("total_area_m2")}
                for b in by_bldg_raw
            ]
            building_count = len(by_bldg)
            gfa_candidate = spaces_res.get("areas_total_area_m2")
        else:
            room_count = 0
            total_room_area = 0.0
            by_bldg = []
            building_count = 0
            gfa_candidate = None

        # Unit register from KPIs
        kpi_res = _http_get(f"/api/projects/{pid}/kpis")
        if isinstance(kpi_res, dict) and "summary" in kpi_res:
            kpi_summ = kpi_res["summary"]
            tot_units = kpi_summ.get("total_units")
            unit_reg = {
                "total_units": tot_units,
                "sold_units": kpi_summ.get("sold_units"),
                "available_units": kpi_summ.get("available_units"),
                "total_saleable_area_m2": kpi_res.get("areas", {}).get("total_saleable_area")
            }
        else:
            tot_units = None
            unit_reg = None

        # Honest GFA / Plot / Units status
        gfa_field = (
            {"value_m2": gfa_candidate, "basis": "area scheme"}
            if gfa_candidate and gfa_candidate > 0
            else {"value_m2": None, "status": "not available: no GFA area scheme in model"}
        )
        plot_field = {"value_m2": None, "status": "not available: no plot boundary defined in project"}
        units_field = (
            {"count": tot_units, "register": unit_reg}
            if tot_units is not None and tot_units > 0
            else {"count": None, "status": "not available: no unit register or spaces defined"}
        )

        summary_payload: Dict[str, Any] = {
            "project": {
                "id": proj.get("id"),
                "name": proj.get("name"),
                "origin_crs": proj.get("origin_crs"),
                "origin": {
                    "easting": proj.get("origin_easting"),
                    "northing": proj.get("origin_northing"),
                    "elevation": proj.get("origin_elevation")
                },
                "is_confidential": proj.get("is_confidential", False)
            },
            "models": {
                "total_count": model_count,
                "by_discipline": disc_counts,
                "items": models_list
            },
            "buildings": {
                "building_count": building_count,
                "by_building": by_bldg
            },
            "rooms": {
                "room_count": room_count,
                "total_room_area_m2": total_room_area
            },
            "unit_register": unit_reg if unit_reg else {"status": "not available: no unit register"},
            "plot_area": plot_field,
            "gfa": gfa_field,
            "units": units_field
        }

        if detail == "full" and isinstance(spaces_res, dict) and "spaces" in spaces_res:
            summary_payload["spaces_inventory"] = spaces_res.get("spaces", [])[:500]

        dumped = json.dumps(summary_payload, indent=2)
        max_bytes = 200000 if detail == "full" else 20000
        if len(dumped.encode("utf-8")) > max_bytes:
            summary_payload["truncated"] = True
            if "spaces_inventory" in summary_payload:
                del summary_payload["spaces_inventory"]
            if "models" in summary_payload and "items" in summary_payload["models"]:
                summary_payload["models"]["items"] = summary_payload["models"]["items"][:20]
            dumped = json.dumps(summary_payload, indent=2)

        return dumped

    elif name == "get_4d_phasing":
        res = _http_get(f"/api/projects/{pid}/phasing/timeline")
        return json.dumps(res, indent=2)

    elif name == "check_authority_compliance":
        fire = _http_get(f"/api/projects/{pid}/fire-egress")
        landscape = _http_get(f"/api/projects/{pid}/landscape/metrics")
        clashes = _http_get(f"/api/projects/{pid}/clashes")
        return json.dumps({
            "project_id": pid,
            "fire_egress": fire,
            "landscape": landscape,
            "clashes": clashes,
            "concept_summary_pdf_url": f"{MT_API_URL}/api/projects/{pid}/authority-dossier.pdf"
        }, indent=2)

    elif name == "get_landscape_microclimate":
        res = _http_get(f"/api/projects/{pid}/landscape/metrics")
        return json.dumps(res, indent=2)

    elif name == "get_bim_clashes":
        res = _http_get(f"/api/projects/{pid}/clashes")
        return json.dumps(res, indent=2)

    elif name == "query_bim_elements":
        disc = args.get("discipline")
        storey = args.get("storey")
        cat = args.get("category")
        try:
            limit = int(args.get("limit", 200))
        except (ValueError, TypeError):
            limit = 200
        limit = min(max(1, limit), 2000)

        models_res = _http_get(f"/api/projects/{pid}/models")
        if not isinstance(models_res, list):
            return json.dumps({"error": "Failed to fetch models", "detail": str(models_res)}, indent=2)

        target_models = []
        for m in models_res:
            m_disc = (m.get("discipline") or "").strip().upper()
            if disc and m_disc != disc.strip().upper():
                continue
            target_models.append(m)

        all_elements = []
        for m in target_models:
            m_id = m.get("id")
            query_parts = [f"limit={limit}"]
            if cat:
                query_parts.append(f"ifc_type={urllib.request.quote(cat)}")
            if storey:
                query_parts.append(f"storey={urllib.request.quote(storey)}")
            q_str = "&".join(query_parts)
            elems = _http_get(f"/api/models/{m_id}/elements?{q_str}")
            if isinstance(elems, list):
                for e in elems:
                    all_elements.append({
                        "id": e.get("id"),
                        "global_id": e.get("global_id"),
                        "ifc_type": e.get("ifc_type"),
                        "storey": e.get("storey"),
                        "model_id": m_id,
                        "discipline": m.get("discipline")
                    })

        total = len(all_elements)
        returned = all_elements[:limit]
        return json.dumps({
            "project_id": pid,
            "filters": {"discipline": disc, "storey": storey, "category": cat},
            "limit": limit,
            "total": total,
            "returned": len(returned),
            "truncated": total > len(returned),
            "elements": returned
        }, indent=2)

    elif name == "spacio_export_context":
        res = _http_get(f"/api/projects/{pid}/concepts/context")
        return json.dumps(res, indent=2)

    elif name == "spacio_concept_advice":
        prompt = args.get("prompt", "")
        provider = args.get("provider", "local")
        if provider == "local":
            local_url = loopback_url(os.environ.get("SPACIO_LOCAL_AI_URL", ""), "http://localhost:11434/v1/chat/completions")
            local_model = os.environ.get("SPACIO_LOCAL_AI_MODEL", "qwen2.5-coder")
            body = {
                "model": local_model,
                "messages": [
                    {"role": "system", "content": "You are an expert AEC & Urban Masterplanning AI Architect."},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.2
            }
            try:
                req = urllib.request.Request(
                    local_url,
                    data=json.dumps(body).encode(),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode())
                    advice = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                    return json.dumps({"provider": "local", "model": local_model, "advice": advice}, indent=2)
            except Exception as e:
                return json.dumps({
                    "provider": "local",
                    "model": local_model,
                    "status": "unavailable",
                    "detail": f"Local Ollama service unreachable at {local_url}: {e}"
                }, indent=2)
        else:
            key_env = "ANTHROPIC_API_KEY" if provider == "claude" else "OPENAI_API_KEY"
            if not os.environ.get(key_env):
                return json.dumps({
                    "provider": provider,
                    "status": "not_configured",
                    "detail": f"Environment variable {key_env} is not set for {provider} provider"
                }, indent=2)
            return json.dumps({"provider": provider, "status": "ready", "note": "Cloud advice configured via API key"}, indent=2)

    elif name == "move_model":
        model_id = args.get("model_id")
        if not model_id:
            return json.dumps({"error": "missing model_id"}, indent=2)
        try:
            model_id = int(model_id)
        except (ValueError, TypeError):
            return json.dumps({"error": "invalid model_id", "detail": "model_id must be an integer"}, indent=2)

        payload = {}
        for k in ("place_x", "place_y", "place_z", "place_rot_deg", "dx", "dy", "dz", "drotation_deg"):
            if k in args and args[k] is not None:
                payload[k] = float(args[k])
        if "x" in args and "place_x" not in payload and args["x"] is not None:
            payload["place_x"] = float(args["x"])
        if "y" in args and "place_y" not in payload and args["y"] is not None:
            payload["place_y"] = float(args["y"])
        if "z" in args and "place_z" not in payload and args["z"] is not None:
            payload["place_z"] = float(args["z"])
        if "rotation_deg" in args and "place_rot_deg" not in payload and args["rotation_deg"] is not None:
            payload["place_rot_deg"] = float(args["rotation_deg"])

        res = _http_request("PATCH", f"/api/models/{model_id}/placement", payload)
        if "error" in res or ("detail" in res and res.get("status_code", 200) >= 400):
            return json.dumps(res, indent=2)
        return json.dumps({
            "ok": True,
            "model_id": model_id,
            "project_id": pid,
            "before": res.get("before"),
            "after": {
                "place_x": res.get("place_x"),
                "place_y": res.get("place_y"),
                "place_z": res.get("place_z"),
                "place_rot_deg": res.get("place_rot_deg"),
            },
            "change_id": res.get("change_id"),
        }, indent=2)

    elif name == "create_issue":
        title = args.get("title", "").strip()
        if not title:
            return json.dumps({"error": "missing title"}, indent=2)
        payload = {
            "title": title,
            "description": args.get("description", ""),
            "priority": args.get("priority", "normal"),
            "assigned_to": args.get("assignee"),
        }
        elem_gid = args.get("element_global_id")
        if elem_gid:
            payload["linked_elements"] = [{"global_id": elem_gid}]
        res = _http_request("POST", f"/api/projects/{pid}/issues", payload)
        if "error" in res or ("detail" in res and res.get("status_code", 200) >= 400):
            return json.dumps(res, indent=2)
        return json.dumps({
            "ok": True,
            "issue_id": res.get("id"),
            "guid": res.get("guid"),
            "title": res.get("title"),
            "status": res.get("status"),
            "change_id": res.get("change_id"),
        }, indent=2)

    elif name == "list_ai_changes":
        limit = args.get("limit", 50)
        res = _http_get(f"/api/projects/{pid}/ai-changes?limit={limit}")
        return json.dumps(res, indent=2)

    elif name == "undo_ai_change":
        cid = args.get("change_id")
        if not cid:
            return json.dumps({"error": "missing change_id"}, indent=2)
        res = _http_request("POST", f"/api/projects/{pid}/ai-changes/{cid}/undo", {})
        return json.dumps(res, indent=2)

    return json.dumps({"error": f"Unknown tool: {name}"})


def handle_request(request: Dict[str, Any]) -> Dict[str, Any]:
    """Process a single JSON-RPC 2.0 request."""
    req_id = request.get("id")
    method = request.get("method")
    params = request.get("params", {})

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {
                    "tools": {}
                },
                "serverInfo": {
                    "name": "masterplan-twin-mcp",
                    "version": "1.0.0"
                }
            }
        }

    elif method == "notifications/initialized":
        return {}

    elif method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    elif method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": TOOLS
            }
        }

    elif method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments", {})
        output_text = execute_tool(tool_name, tool_args)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": output_text
                    }
                ]
            }
        }

    else:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32601,
                "message": f"Method not found: {method}"
            }
        }


def main():
    """Main stdio JSON-RPC loop."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            resp = handle_request(req)
            if resp:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        except json.JSONDecodeError:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {
                    "code": -32700,
                    "message": "Parse error: Invalid JSON"
                }
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
