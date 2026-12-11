import json
import os
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app import account_link as al
from app.auth import require_admin, require_authenticated
from app.config import get_repo_root, settings
from app.database import get_db
from app.llm.service import get_today_request_count, is_provider_configured
from app.schemas import LLMStatusResponse

router = APIRouter(prefix="/api/llm", tags=["llm"])

HOSTED_MESSAGE = (
    "This option is part of the desktop version. On the web version the AI assistant is set up for everyone "
    "by the service, so it can't be changed from your browser."
)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _desktop_only() -> None:
    """These options change the AI settings for the whole server or write files on it.
    They are for the desktop version (one person, one computer), never for the shared web version."""
    if al.hosted():
        raise HTTPException(status_code=403, detail=HOSTED_MESSAGE)


def _loopback_base_url(raw: str) -> str:
    """A local AI engine runs on this computer: only a loopback address is accepted, so the
    server can't be pointed at another machine and send prompts there."""
    try:
        parsed = urlparse(raw)
    except ValueError:
        parsed = None
    if not parsed or parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() not in LOOPBACK_HOSTS:
        raise HTTPException(
            status_code=400,
            detail="The local AI address must be on this computer (localhost or 127.0.0.1), for example http://localhost:11434/v1",
        )
    return raw


def _get_claude_desktop_config_path() -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / "Claude" / "claude_desktop_config.json"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def _generate_mcp_config() -> dict:
    repo_root = get_repo_root()
    server_script = str((repo_root / "mcp_server.py").resolve())
    python_exe = sys.executable
    return {
        "mcpServers": {
            "masterplan-twin": {
                "command": python_exe,
                "args": [server_script],
                "env": {
                    "MT_API_URL": "http://127.0.0.1:8810",
                    "MT_API_TOKEN": "",
                    "SPACIO_API_URL": "http://127.0.0.1:8777",
                },
            }
        }
    }


def _probe_local_ollama() -> dict:
    url = "http://localhost:11434/api/tags"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name") for m in data.get("models", []) if m.get("name")]
            return {"running": True, "models": models}
    except Exception:
        return {"running": False, "models": []}


@router.get("/status", response_model=LLMStatusResponse)
def get_llm_status(db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Returns provider, model, configured (yes/no), today's usage, and daily limit."""
    today_count = get_today_request_count(db)
    return LLMStatusResponse(
        provider=settings.llm_provider,
        model=settings.current_llm_model,
        configured=is_provider_configured(),
        today_requests=today_count,
        daily_limit=settings.llm_daily_request_limit,
    )


@router.get("/providers")
def get_llm_providers(_user=Depends(require_authenticated)):
    """Live discovery of installed local engines (Ollama/Qwen) and Claude Desktop MCP status."""
    if al.hosted():
        return {
            "hosted": True,
            "message": HOSTED_MESSAGE,
            "active_provider": settings.llm_provider,
            "active_model": settings.current_llm_model,
            "is_configured": is_provider_configured(),
        }
    ollama_info = _probe_local_ollama()
    claude_cfg_path = _get_claude_desktop_config_path()
    claude_configured = False
    if claude_cfg_path.is_file():
        try:
            with open(claude_cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                claude_configured = "masterplan-twin" in data.get("mcpServers", {})
        except Exception:
            pass

    return {
        "hosted": False,
        "active_provider": settings.llm_provider,
        "active_model": settings.current_llm_model,
        "is_configured": is_provider_configured(),
        "openai_base_url": settings.openai_base_url,
        "local_ollama": ollama_info,
        "claude_desktop": {
            "config_path": str(claude_cfg_path),
            "is_configured": claude_configured,
            "folder_exists": claude_cfg_path.parent.is_dir(),
        },
    }


@router.post("/connect-local")
def connect_local_ai(body: dict = Body(...), _user=Depends(require_admin)):
    """1-Click connect to Local AI (Qwen 2.5 / DeepSeek via Ollama) with zero config files."""
    _desktop_only()
    model = (body.get("model") or "qwen2.5-coder").strip()
    base_url = _loopback_base_url((body.get("base_url") or "http://localhost:11434/v1").strip())
    os.environ["MT_LLM_PROVIDER"] = "local"
    os.environ["MT_OPENAI_BASE_URL"] = base_url
    os.environ["MT_LLM_MODEL"] = model
    return {
        "success": True,
        "provider": "local",
        "model": model,
        "base_url": base_url,
        "message": f"Successfully connected to Local AI ({model}) at {base_url}! Zero cost, 100% private.",
    }


@router.post("/connect-cloud")
def connect_cloud_ai(body: dict = Body(...), _user=Depends(require_admin)):
    """1-Click connect to Cloud AI (ChatGPT, Claude, or Google Gemini)."""
    _desktop_only()
    provider = (body.get("provider") or "openai").strip().lower()
    api_key = (body.get("api_key") or "").strip()
    model = (body.get("model") or "").strip()

    if not api_key:
        raise HTTPException(status_code=400, detail="API key is required for cloud providers")

    if provider == "openai":
        os.environ["MT_LLM_PROVIDER"] = "openai"
        os.environ["MT_OPENAI_API_KEY"] = api_key
        os.environ["MT_LLM_MODEL"] = model or "gpt-4o"
        os.environ.pop("MT_OPENAI_BASE_URL", None)
    elif provider == "anthropic":
        os.environ["MT_LLM_PROVIDER"] = "anthropic"
        os.environ["MT_ANTHROPIC_API_KEY"] = api_key
        os.environ["MT_LLM_MODEL"] = model or "claude-3-5-sonnet-20241022"
    elif provider == "google":
        os.environ["MT_LLM_PROVIDER"] = "google"
        os.environ["MT_GOOGLE_API_KEY"] = api_key
        os.environ["MT_LLM_MODEL"] = model or "gemini-2.0-flash"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported cloud provider: {provider}")

    return {
        "success": True,
        "provider": provider,
        "model": os.environ.get("MT_LLM_MODEL"),
        "message": f"Successfully connected to {provider.title()} ({os.environ.get('MT_LLM_MODEL')})!",
    }


@router.post("/setup-claude-mcp")
def setup_claude_mcp(_user=Depends(require_admin)):
    """1-Click automatic configuration of Claude Desktop MCP configuration file."""
    _desktop_only()
    cfg_path = _get_claude_desktop_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)

    data = {}
    if cfg_path.is_file():
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}

    mcp_spec = _generate_mcp_config()
    data.setdefault("mcpServers", {})["masterplan-twin"] = mcp_spec["mcpServers"]["masterplan-twin"]

    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    return {
        "success": True,
        "config_path": str(cfg_path),
        "message": "Claude Desktop configured automatically! Simply launch or restart Claude Desktop.",
    }


@router.get("/mcp-config")
def get_mcp_config(_user=Depends(require_authenticated)):
    """Returns the ready-to-copy MCP configuration JSON."""
    _desktop_only()
    return _generate_mcp_config()
