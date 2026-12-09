# Masterplan Twin & REA Spacio — Model Context Protocol (MCP) Guide

This guide explains how to connect **Claude AI (Claude Desktop / Claude Code)**, **ChatGPT / Codex**, **Cursor**, and **Local AI (Qwen / Ollama)** to Masterplan Twin and REA Spacio.

---

## 1. Connecting Claude Desktop

Claude Desktop natively speaks the **Model Context Protocol (MCP)**. Once configured, Claude can directly call your twin's tools to query 3D BIM models, 4D construction phasing, statutory compliance, and landscape performance.

### Configuration
Open your Claude Desktop configuration file:
* **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
* **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`

Add the `masterplan-twin` MCP server:

```json
{
  "mcpServers": {
    "masterplan-twin": {
      "command": "C:/3EH/masterplan_twin/backend/.venv/Scripts/python.exe",
      "args": [
        "C:/3EH/masterplan_twin/mcp_server.py"
      ],
      "env": {
        "MT_API_URL": "http://127.0.0.1:8810",
        "MT_API_TOKEN": "",
        "SPACIO_API_URL": "http://127.0.0.1:8777"
      }
    }
  }
}
```

Restart Claude Desktop. A **hammer (tools) icon** will appear in the chat bar with all Masterplan Twin & Spacio tools enabled.

---

## 2. Tools Available to the AI

| Tool Name | Capability Description |
| :--- | :--- |
| `get_project_summary` | Retrieves high-level spatial statistics: project CRS, loaded models and per-discipline counts, building and room totals, and unit register metrics if available (compact $\le 20\text{ KB}$). |
| `get_4d_phasing` | Inspects 4D construction phasing timeline and progress (passes through programme availability from backend). |
| `check_authority_compliance` | Checks project screening data including fire egress availability, imported concept landscape metrics, and inter-discipline clashes. |
| `get_landscape_microclimate` | Retrieves landscape and microclimate metrics imported from concept design packages (if available). |
| `get_bim_clashes` | Inspects inter-discipline geometric clashes and headroom clearance warnings. |
| `query_bim_elements` | Queries spatial BIM elements (walls, slabs, columns, spaces) by discipline, storey, or IFC category with pagination. |
| `spacio_export_context` | Exports real 3D surrounding building footprints and site georeference from Masterplan Twin for REA Spacio concept design. |
| `spacio_concept_advice` | Requests architectural advice from Local AI (Qwen via Ollama) or Cloud AI. |

> [!NOTE]
> **Confidential Project Guard**: Any project flagged as confidential (`is_confidential = true`) is automatically blocked from all MCP tools. Data from confidential projects is never transmitted to AI clients.
>
> **Data Privacy Notice**: When connected to Cloud AI providers (Claude, OpenAI), tool outputs leave your local machine and are sent to the external provider. When connected to Local AI (Ollama/Qwen), all processing remains strictly on your local machine.

---

## 3. Connecting Local AI (Qwen / DeepSeek via Ollama)

You can run Masterplan Twin's built-in "Ask AI" bar and Spacio advisory engine locally and offline using open-source models like **Qwen 2.5** or **DeepSeek**.

### Step 1: Run Ollama
Install Ollama and pull your preferred model:
```bash
ollama run qwen2.5-coder
# or
ollama run qwen2.5:7b
```

### Step 2: Configure Masterplan Twin
Set the environment variables before starting the backend (or in `.env`):
```bash
# Set provider to local OpenAI-compatible endpoint
set MT_LLM_PROVIDER=local
set MT_OPENAI_BASE_URL=http://localhost:11434/v1
set MT_LLM_MODEL=qwen2.5-coder
```

Now, questions asked in the twin's UI or via MCP will be processed by your local Qwen model on-device with zero API token costs.

---

## 4. Connecting ChatGPT / OpenAI Codex

To connect ChatGPT (via GPT-4o, o1, or Codex) inside Masterplan Twin:
```bash
set MT_LLM_PROVIDER=openai
set MT_OPENAI_API_KEY=sk-...
set MT_LLM_MODEL=gpt-4o
```

---

## 5. Connecting Cursor IDE / Windsurf

In Cursor:
1. Go to **Settings** $\rightarrow$ **Features** $\rightarrow$ **MCP**.
2. Click **Add New MCP Server**.
3. Set:
   * **Name**: `masterplan-twin`
   * **Type**: `command`
   * **Command**: `C:/3EH/masterplan_twin/backend/.venv/Scripts/python.exe C:/3EH/masterplan_twin/mcp_server.py`
4. Cursor Composer and Chat now have direct agentic access to the AEC Twin.
