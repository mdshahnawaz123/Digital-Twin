"""Link to the optional REA Spacio design-options studio.

Masterplan Twin remains the system of record. The studio is a separate local app that
creates and edits early-stage massing options. The browser opens it in a new tab and
the user brings a chosen option back as IFC/Excel through the normal import paths.
"""
from __future__ import annotations

import ipaddress
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends

from app.auth import require_authenticated
from app.config import settings

router = APIRouter(prefix="/api/design-options", tags=["design-options"])

STUDIO_NAME = "REA Spacio"
STATUS_HOST_DISALLOWED_DETAIL = (
    "Status check only allowed for loopback or private LAN; "
    "use localhost or an IP address of this computer / the office network."
)


def _is_allowed_status_host(hostname: str | None) -> bool:
    """Return True if hostname is literal 'localhost' or an IP that is loopback or private LAN, or if remote studio is enabled."""
    if not hostname:
        return False
    h = hostname.strip("[]").lower()
    if h == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
        if ip.is_loopback or ip.is_private:
            return True
        if ip.is_link_local:
            return False
    except ValueError:
        pass
    if settings.design_studio_allow_remote:
        return True
    return False


def _studio_config() -> dict[str, Any]:
    raw = settings.design_studio_url
    if not raw:
        return {
            "enabled": False,
            "name": STUDIO_NAME,
            "url": "",
            "health_url": "",
            "error": "MT_DESIGN_STUDIO_URL is empty.",
        }

    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return {
            "enabled": False,
            "name": STUDIO_NAME,
            "url": "",
            "health_url": "",
            "error": "MT_DESIGN_STUDIO_URL must be an http(s) URL with a host.",
        }
    if parsed.username or parsed.password:
        return {
            "enabled": False,
            "name": STUDIO_NAME,
            "url": "",
            "health_url": "",
            "error": "MT_DESIGN_STUDIO_URL must not contain credentials.",
        }

    return {
        "enabled": True,
        "name": STUDIO_NAME,
        "url": raw,
        "health_url": urljoin(raw, "api/health"),
        "error": None,
    }


def _probe_studio(health_url: str) -> dict[str, Any]:
    parsed = urlparse(health_url)
    if not _is_allowed_status_host(parsed.hostname):
        return {
            "reachable": False,
            "latency_ms": None,
            "status_code": None,
            "detail": STATUS_HOST_DISALLOWED_DETAIL,
        }

    started = time.perf_counter()
    try:
        req = Request(health_url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=settings.design_studio_timeout_seconds) as response:  # noqa: S310 - env-configured local URL
            latency = round((time.perf_counter() - started) * 1000, 1)
            return {
                "reachable": True,
                "latency_ms": latency,
                "status_code": getattr(response, "status", 200),
                "detail": "",
            }
    except HTTPError as exc:
        # Any HTTP response proves the service is listening; the exact status is still useful.
        latency = round((time.perf_counter() - started) * 1000, 1)
        return {
            "reachable": True,
            "latency_ms": latency,
            "status_code": exc.code,
            "detail": f"HTTP {exc.code}",
        }
    except (URLError, TimeoutError, OSError) as exc:
        latency = round((time.perf_counter() - started) * 1000, 1)
        return {
            "reachable": False,
            "latency_ms": latency,
            "status_code": None,
            "detail": str(getattr(exc, "reason", exc)),
        }


@router.get("/config")
def get_design_options_config(_user=Depends(require_authenticated)):
    """Return the env-configured studio link. No caller-supplied URL is accepted."""
    return _studio_config()


@router.get("/status")
def get_design_options_status(_user=Depends(require_authenticated)):
    """Probe the configured studio's health endpoint from the backend."""
    cfg = _studio_config()
    if not cfg["enabled"]:
        return {**cfg, "reachable": False, "latency_ms": None, "status_code": None}

    parsed = urlparse(cfg["health_url"])
    if not _is_allowed_status_host(parsed.hostname):
        return {
            **cfg,
            "reachable": False,
            "latency_ms": None,
            "status_code": None,
            "detail": STATUS_HOST_DISALLOWED_DETAIL,
        }

    probe = _probe_studio(cfg["health_url"])
    return {**cfg, **probe}
