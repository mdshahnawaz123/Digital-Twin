# Offline Local Agentic AI Architecture & Change Record

**Date:** 2026-12-29  
**Scope:** Masterplan Twin (`C:\3EH\masterplan_twin`) + REA Spacio (`C:\3EH\rea_spacio`) + Local `llama.cpp` + DeepSeek Harness (`dsh`)  
**Goal:** Run a 100% offline, $0 API-cost Agentic AI stack on a local workstation where users can **read and write** project data across both Masterplan Twin and REA Spacio from the browser with zero internet access, optimistic concurrency, and built-in Undo.

---

## 1. Architecture Overview (100% Offline, $0 Cost)

```text
Browser (100% Loopback / Offline)
  ├── DeepSeek Harness Web UI   http://127.0.0.1:3080   (Agentic AI chat + tool calls + approvals)
  ├── Masterplan Twin 3D App    http://127.0.0.1:8810   (IFC 3D viewer, clashes, 4D, BOQ, issues)
  └── REA Spacio 3D App         http://127.0.0.1:8777   (Feasibility massing, GPU path tracer, 2s sync)
                │
                ▼
  DeepSeek Harness (`dsh` v0.4.0-rc.1, launched offline via cached `node ...\bin.js`)
    ├── LLM Brain  ──► Local `llama-server.exe` (http://127.0.0.1:8080/v1)
    │                  Model: Qwen3-14B-Q4_K_M.gguf (8.38 GB, 100% GPU on RTX 5080 16 GB VRAM)
    └── MCP Hands  ──► `C:\3EH\masterplan_twin\mcp_server.py` (18 stdio MCP tools)
                         ├── Masterplan Twin REST API (http://127.0.0.1:8810)
                         └── REA Spacio REST API      (http://127.0.0.1:8777)
```

### Hardware Verified On
- **GPU:** NVIDIA GeForce RTX 5080 Laptop GPU (16 GB VRAM — ~13.6 GB used with 32K context, 100% GPU offload)
- **CPU / RAM:** Intel Core Ultra 9 275HX / 63.4 GB RAM
- **Measured Local Speed:** ~606 tok/s prompt evaluation, ~41–49 tok/s generation

---

## 2. Files Created & Modified

| Action | File Path | Purpose |
|---|---|---|
| **Installed** | `C:\modelLib\llama.cpp\llama-server.exe` (+ CUDA 13.5 DLLs) | `llama.cpp` `b13792` Windows CUDA 13.5 x64 binary for RTX 5080 |
| **Downloaded** | `C:\modelLib\gguf\Qwen3-14B-Q4_K_M.gguf` | Local 8.38 GB GGUF model with native `--jinja` tool calling |
| **Created** | `C:\3EH\masterplan_twin\dsh-masterplan-mcp.patch.yml` | Cordis overlay wiring `mcp_server.py` (`masterplan_twin`) and `local-llama` (`http://127.0.0.1:8080/v1`) as default model in `dsh` |
| **Created** | `C:\3EH\masterplan_twin\Start Offline AI Stack.ps1` | One-command Windows PowerShell 5.1 launcher that boots all 4 services **100% offline** (no `npx`, no internet) |
| **Modified** | `C:\3EH\masterplan_twin\mcp_server.py` | Added 6 new REA Spacio Read/Write/Undo MCP tools (`spacio_list_projects`, `spacio_get_project`, `spacio_add_building`, `spacio_update_building`, `spacio_update_brief`, `spacio_undo_project`) with optimistic `base_version` concurrency and loopback-only HTTP safety |
| **Created** | `C:\3EH\masterplan_twin\docs\OFFLINE_LOCAL_AI_ARCHITECTURE.md` | This design and change record |
| **Created** | `C:\3EH\rea_spacio\web\js\ai-assistant-panel.js` | In-app Local AI Assistant drawer inside REA Spacio (`app.html`) calling loopback `llama-server` (`Qwen3-14B`) with 7 live 3D tools (`get_project_info`, `add_building`, `update_building`, `delete_building`, `update_brief`, `toggle_street_map`, `undo_last_change`) and full Undo |
| **Modified** | `C:\3EH\rea_spacio\web\app.html` & `web\js\app.js` | Added left-dock **AI** button + drawer and enabled `Street map under the model` automatically on project load when a project has a map `origin` (silent fallback offline) |

*Note: Zero modifications were made to `C:\3EH\rea_spacio\server.py` or any user project data; REA Spacio’s existing `/api/projects` validation, optimistic version locking, and snapshot history are reused directly.*

---

## 3. Complete MCP Tool Inventory (18 Tools)

### Masterplan Twin Tools (12 — Existing)
- **Read:** `get_project_summary`, `get_4d_phasing`, `check_authority_compliance`, `get_landscape_microclimate`, `get_bim_clashes`, `query_bim_elements`, `spacio_export_context`, `spacio_concept_advice`, `list_ai_changes`
- **Write / Undo:** `move_model`, `create_issue`, `undo_ai_change`

### REA Spacio Tools (6 — Newly Added)
- **Read:**
  - `spacio_list_projects` — list all local REA Spacio projects (`spacio_project_id`, `name`, `version`, `confidential`).
  - `spacio_get_project` — inspect plot bounds/area, brief targets, active alternative, and all buildings/masses.
- **Write (validated + optimistic `base_version` + automatic history snapshot):**
  - `spacio_add_building` — add a rectangular building (`name`, `use`, `floors` 1–120, `width`/`depth` 4–300 m, `ftf` 2.2–12 m, `base`, optional `x`/`y` defaulting to plot center).
  - `spacio_update_building` — modify an existing building’s `name`, `use`, `floors`, `ftf`, or `base`.
  - `spacio_update_brief` — update brief targets (`target_gfa`, `max_far`, `max_coverage`, `max_height`, `max_floors`, setbacks, floor-to-floor heights).
- **Undo:**
  - `spacio_undo_project` — restore the previous saved snapshot (or a specific `target_version`) via `POST /api/projects/<id>/restore`.

---

## 4. How to Run 100% Offline (No Internet Required)

Run the launcher in PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File "C:\3EH\masterplan_twin\Start Offline AI Stack.ps1"
```

What it starts (skipping any service already listening):
1. **Masterplan Twin** → `http://127.0.0.1:8810` (`MT_ALLOW_REAL_DB_WRITE=true`)
2. **REA Spacio** → `http://127.0.0.1:8777` (`SPACIO_LOCAL_AI_URL=http://127.0.0.1:8080/v1/chat/completions`, `SPACIO_LOCAL_AI_MODEL=qwen3-14b`)
3. **Local `llama-server`** → `http://127.0.0.1:8080/v1` (`Qwen3-14B-Q4_K_M.gguf`, 32K context, `--jinja`)
4. **Offline `dsh web`** → `http://127.0.0.1:3080` (executed via `node <cached_dsh_bin.js>` — zero `npx` network lookup)

### Usage Tips
- Always start a **New session (`+`)** in `dsh web` with **`Qwen3-14B (Local RTX 5080)`** selected in the bottom-right model picker.
- When the AI runs `spacio_add_building`, `spacio_update_building`, or `spacio_update_brief`, REA Spacio’s built-in teamwork sync (~2s polling) detects the new version so you can see the change live in `http://127.0.0.1:8777` (or revert immediately with `spacio_undo_project`).

---

## 5. Hosted Server Mode (Local RTX 5080 AI + Live `reaspacio.duckdns.org`)

To keep `llama-server` (`Qwen3-14B`) running locally on your PC at **$0 cost** while targeting your hosted Oracle Cloud server (`https://twin.reaspacio.duckdns.org` and `https://spacio.reaspacio.duckdns.org`), set these environment variables in PowerShell before starting `dsh web`:

```powershell
$env:MT_ALLOW_REMOTE_HTTPS = "1"
$env:MT_API_URL            = "https://twin.reaspacio.duckdns.org"
$env:MT_API_TOKEN          = "<your personal AI Connect token from twin.reaspacio.duckdns.org>"
$env:SPACIO_API_URL        = "https://spacio.reaspacio.duckdns.org"
$env:SPACIO_SESSION_COOKIE = "<your personal rea_session cookie from account.reaspacio.duckdns.org>"
```

Plain `http://` to non-loopback hosts is always refused by `mcp_server.py`.

### Deploying Updates on the Oracle Cloud Server
SSH into the Oracle Cloud VM (`ubuntu@<server-ip>`) and run:
```bash
cd ~/rea/masterplan_twin
git pull origin master
cd platform/deploy
docker compose up -d --build
docker compose ps
```

---

## 6. Verification Evidence

1. **Local `llama-server` Tool-Calling Test:** Passed (`605.8 t/s` prompt, `48.8 t/s` generation, structured `tool_calls` JSON output).
2. **Automated REA Spacio MCP Read/Write/Undo Suite (against live `:8777` on an isolated temporary project):**
   - `spacio_list_projects` → listed 26 projects.
   - `spacio_get_project` → read project structure cleanly.
   - `spacio_add_building` → added `Test Tower` (10F, 30×20 m), version `1 → 2`.
   - `spacio_update_building` → updated to 14F, version `2 → 3`.
   - `spacio_update_brief` → updated `target_gfa=18000`, `max_far=3.5`, version `3 → 4`.
   - `spacio_undo_project` → restored snapshot `v3` as `v5`.
   - Temporary project deleted; all user projects untouched.
3. **End-to-End Browser Test (`dsh web` + `Qwen3-14B` + `mcp_server.py`):** Verified live `mcp__masterplan_twin__get_project_summary` call returning Project 1 data (`EPSG:3997`, 31 models, 6 buildings, 1,560 rooms, 134 units) at ~41 tok/s with zero `ACCOUNT_QUOTA` errors.

---

## 7. Known Limitations & Next Phase

- **Two-tab UX (Phase 1):** Currently the AI chat runs in `dsh web` (`:3080`) while the 3D viewers run in `:8810` and `:8777`. For Phase 2, embedding an in-app SSE chat drawer inside Masterplan Twin (`:8810`) driven by `dsh --profile sdk-minimal` behind `ai_gateway.py` will unify chat + 3D viewing + RBAC into one tab.
- **Node version notice:** `dsh@0.4.0-rc.1` declares `engines.node >= 24.22.3`; it currently runs cleanly on the installed Node `v22.19.0`, though upgrading Node to 24+ is recommended for future `dsh` updates.
- **Map tiles / OSM when fully offline:** REA Spacio’s core 3D editing, calculations, drawings, GPU Path Tracer, and local AI work 100% offline; only OSM address search, map tiles, and DEM terrain fetches require internet.
