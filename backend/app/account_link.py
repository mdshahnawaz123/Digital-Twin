"""Web version: sign-in with the shared REA account (the same account as REA Spacio), credits and the subscription.

Off unless MT_HOSTED=1 (with MT_AUTH_ENABLED=true). The local install keeps its own users and passwords.
How it works: GET /api/auth/rea reads the REA account session cookie (set by the account service on the shared
parent domain), checks it server to server, finds or creates the Masterplan Twin user "rea:<account id>" with a
firm of their own, and starts an ordinary Masterplan Twin session (session_id cookie + CSRF token). Every existing
role, firm and CSRF check then applies unchanged. Heavy actions (IFC upload, Excel / GIS / COBie exports, AI) spend
one credit through the account service; the subscription covers them.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from typing import Optional
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request

SESSION_COOKIE = "rea_session"
_cache: dict = {}
_lock = threading.Lock()


def hosted() -> bool:
    return os.getenv("MT_HOSTED") == "1"


def public_origin() -> str:
    return (os.getenv("MT_PUBLIC_ORIGIN") or "").rstrip("/")


def account_url() -> str:
    return (os.getenv("ACCOUNT_URL") or "").rstrip("/")


def _internal_url() -> str:
    return (os.getenv("ACCOUNT_INTERNAL_URL") or account_url()).rstrip("/")


def service_key() -> str:
    return os.getenv("ACCOUNT_SERVICE_KEY") or ""


def check_config() -> None:
    """Called at start-up: hosted mode refuses to run half-configured."""
    if not hosted():
        return
    missing = [n for n, v in (("MT_PUBLIC_ORIGIN", public_origin()), ("ACCOUNT_URL", account_url()), ("ACCOUNT_SERVICE_KEY", service_key())) if not v]
    if missing or len(service_key()) < 32:
        raise RuntimeError("MT_HOSTED=1 needs " + ", ".join(missing or ["ACCOUNT_SERVICE_KEY of 32+ characters"]))
    if os.getenv("MT_AUTH_ENABLED", "false").strip().lower() not in ("true", "1", "yes"):
        raise RuntimeError("MT_HOSTED=1 needs MT_AUTH_ENABLED=true")


def login_url(next_path: str = "/") -> str:
    return f"{account_url()}/login?next=" + quote(public_origin() + next_path, safe="")


def _post(path: str, body: dict) -> tuple[int, dict]:
    try:
        r = httpx.post(_internal_url() + path, json=body, headers={"X-Service-Key": service_key()}, timeout=10)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {}
    except httpx.HTTPError:
        return 503, {"detail": "The account service could not be reached."}


def account_status(token: Optional[str]) -> Optional[dict]:
    """The REA account behind this browser, cached for 30 seconds; None when not signed in."""
    if not token or len(token) > 200:
        return None
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    code, st = _post("/internal/session", {"token": token})
    ok = code == 200 and re.fullmatch(r"[a-f0-9]{32}", str((st.get("user") or {}).get("id") or ""))
    with _lock:
        if len(_cache) > 5000:
            _cache.clear()
        if ok:
            _cache[key] = (now + 30, st)
        else:
            _cache.pop(key, None)
    return st if ok else None


def username_for(account_id: str) -> str:
    return f"rea:{account_id}"


def display_name(st: dict) -> str:
    u = st.get("user") or {}
    return (u.get("name") or u.get("email") or "REA user")[:100]


def ensure_user(db, st: dict):
    """The Masterplan Twin user for this REA account; new accounts get a firm of their own (admin there)."""
    from app.models import Organisation, User

    uid = st["user"]["id"]
    user = db.query(User).filter(User.username == username_for(uid)).first()
    if user:
        return user
    org = Organisation(name=f"{display_name(st)} ({uid[:8]})")
    db.add(org)
    db.flush()
    # never usable for a password sign-in: not a bcrypt hash
    user = User(username=username_for(uid), password_hash="!rea-account:" + secrets.token_hex(8), role="admin", org_id=org.id)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def still_signed_in(request: Request, user) -> bool:
    """In the web version a Masterplan Twin session lasts only while the REA account session does
    (sign-out, account disabled or deleted at the account service ends it here within 30 seconds)."""
    if not hosted() or not str(getattr(user, "username", "")).startswith("rea:"):
        return True
    st = account_status(request.cookies.get(SESSION_COOKIE))
    return bool(st) and username_for(st["user"]["id"]) == user.username


def charge(request: Request, action: str) -> None:
    """One credit for a heavy action in the web version; nothing on the local install. Raises 402 when used up."""
    if not hosted():
        return
    token = request.cookies.get(SESSION_COOKIE)
    rid = secrets.token_hex(16)
    code, out = _post("/internal/usage", {"token": token or "", "app": "twin", "action": action[:120], "request_id": rid})
    if code == 200:
        return
    if code == 402:
        raise HTTPException(status_code=402, detail={"message": out.get("message") or "Your free credits are used up.",
                                                     "subscribe_url": out.get("subscribe_url"), "credits": 0})
    if code == 401:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    raise HTTPException(status_code=503, detail="Credits could not be checked. Try again.")


def charged(action: str):
    """FastAPI dependency: Depends(charged('ifc_upload'))."""
    def dep(request: Request) -> None:
        charge(request, action)
    return dep


def service_ok(request: Request) -> bool:
    key = request.headers.get("x-service-key") or ""
    return bool(service_key()) and hmac.compare_digest(key.encode(), service_key().encode())
