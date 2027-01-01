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
import logging
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Iterator, Optional
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request

logger = logging.getLogger("masterplan_twin.hosted")

SESSION_COOKIE = "rea_session"
HEAVY_JOB_BUSY_MESSAGE = "Another heavy job is running. Try again in a minute."
HEAVY_JOB_RETRY_AFTER = "30"
_cache: dict = {}
_lock = threading.Lock()
_heavy_slot = threading.Lock()


def process_rss_mb(include_children: bool = False) -> float:
    """Current process resident set size (RSS) in MiB (optionally including live child processes)."""
    try:
        import psutil

        proc = psutil.Process(os.getpid())
        total = proc.memory_info().rss
        if include_children:
            for child in proc.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        return round(total / (1024 * 1024), 1)
    except Exception:
        pass
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        pass
    return 0.0


class PeakRssSampler:
    """Samples process RSS while a heavy job runs so short-lived memory spikes are captured."""

    def __init__(self, include_children: bool = False, interval_s: float = 0.05) -> None:
        self._include_children = include_children
        self._interval_s = interval_s
        self._stop = threading.Event()
        self.start_mb = process_rss_mb(include_children=include_children)
        self.peak_mb = self.start_mb
        self._thread = threading.Thread(target=self._run, daemon=True, name="PeakRssSampler")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self._interval_s):
            cur = process_rss_mb(include_children=self._include_children)
            if cur > self.peak_mb:
                self.peak_mb = cur

    def stop(self) -> float:
        self._stop.set()
        self._thread.join(timeout=0.5)
        end_mb = process_rss_mb(include_children=self._include_children)
        if end_mb > self.peak_mb:
            self.peak_mb = end_mb
        return self.peak_mb


@contextmanager
def heavy_job_slot(
    action: str,
    *,
    blocking: bool = False,
    stop_event: Optional[threading.Event] = None,
    include_children: bool = False,
) -> Iterator[None]:
    """Process-wide single heavy-job gate (active only when MT_HOSTED=1) with peak RSS logging."""
    if not hosted():
        yield
        return
    if blocking:
        while not _heavy_slot.acquire(timeout=0.25):
            if stop_event is not None and stop_event.is_set():
                raise RuntimeError("Worker stopping before acquiring heavy job slot")
    else:
        if not _heavy_slot.acquire(blocking=False):
            raise HTTPException(
                status_code=503,
                detail=HEAVY_JOB_BUSY_MESSAGE,
                headers={"Retry-After": HEAVY_JOB_RETRY_AFTER},
            )
    t0 = time.monotonic()
    sampler = PeakRssSampler(include_children=include_children)
    ok = False
    try:
        yield
        ok = True
    finally:
        peak_mb = sampler.stop()
        end_mb = process_rss_mb(include_children=include_children)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        _heavy_slot.release()
        logger.info(
            "heavy_job action=%s ok=%s rss_start_mb=%.1f rss_end_mb=%.1f rss_peak_mb=%.1f elapsed_ms=%.1f",
            action,
            ok,
            sampler.start_mb,
            end_mb,
            peak_mb,
            elapsed_ms,
        )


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


def sign_out_account(token: Optional[str]) -> bool:
    """End the account session behind this browser for both apps. False when the account service did not answer."""
    if not token or len(token) > 200:
        return True
    if _post("/internal/sign-out", {"token": token})[0] != 200:
        return False
    with _lock:
        _cache.pop(hashlib.sha256(token.encode()).hexdigest(), None)
    return True


def forget_account(account_id: str) -> None:
    """A deleted account: the answer that is remembered for half a minute counts no more."""
    with _lock:
        for key in [k for k, (_t, st) in _cache.items() if (st.get("user") or {}).get("id") == account_id]:
            _cache.pop(key, None)


def billing(st: dict) -> Optional[dict]:
    """What the screen says about the person's own subscription. The words and prices are the account service's business; here only the
    state, the day it ends and where to look after it."""
    sub = st.get("subscription") or {}
    state = sub.get("state") or ("active" if sub.get("active") else "none")
    if state not in ("active", "ending", "past_due", "paused", "ended"):
        return None
    page = "/pricing" if state == "ended" else "/billing/portal" + ("?to=card" if state == "past_due" else "")
    return {"state": state, "active": bool(sub.get("active")), "ends_at": sub.get("ends_at") or None, "url": account_url() + page}


def username_for(account_id: str) -> str:
    return f"rea:{account_id}"


def account_id_for_username(username: Optional[str]) -> Optional[str]:
    """The REA account id inside a hosted username ('rea:<32 hex>'), or None."""
    m = re.fullmatch(r"rea:([a-f0-9]{32})", username or "")
    return m.group(1) if m else None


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


def check_can_afford(request: Request) -> Optional[dict]:
    """Verify the caller is signed in and has credits or an active subscription without spending a credit."""
    if not hosted():
        return None
    token = request.cookies.get(SESSION_COOKIE)
    code, st = _post("/internal/session", {"token": token or ""})
    if code == 401:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    if code != 200 or not isinstance(st, dict) or not (st.get("user") or {}).get("id"):
        raise HTTPException(status_code=503, detail="Credits could not be checked. Try again.")
    sub_active = bool((st.get("subscription") or {}).get("active"))
    credits_left = st.get("credits")
    can_run = st.get("can_run")
    if can_run is None:
        can_run = sub_active or (isinstance(credits_left, (int, float)) and credits_left > 0)
    if not can_run:
        free_n = st.get("free_credits")
        msg = (
            f"Your {free_n} free credits are used up. Subscribe to keep using ArchiTwin Concept and ArchiTwin Hub."
            if free_n
            else "Your free credits are used up. Subscribe to keep using ArchiTwin Concept and ArchiTwin Hub."
        )
        raise HTTPException(
            status_code=402,
            detail={
                "message": msg,
                "subscribe_url": f"{account_url()}/pricing" if account_url() else None,
                "credits": 0,
            },
        )
    return st


MAX_CHARGE_ATTEMPTS = 20


def _backoff_seconds(attempts: int) -> int:
    """Exponential retry backoff in seconds: 5, 10, 20, 40, ... capped at 1 hour."""
    return min(3600, 5 * (2 ** min(max(attempts - 1, 0), 10)))


def charge(request: Request, action: str, *, request_id: Optional[str] = None) -> None:
    """One credit for a heavy action in the web version; nothing on the local install. Raises 402 when used up."""
    if not hosted():
        return
    token = request.cookies.get(SESSION_COOKIE)
    rid = request_id or secrets.token_hex(16)
    code, out = _post("/internal/usage", {"token": token or "", "app": "twin", "action": action[:120], "request_id": rid})
    if code == 200:
        return
    if code == 402:
        raise HTTPException(status_code=402, detail={"message": out.get("message") or "Your free credits are used up.",
                                                     "subscribe_url": out.get("subscribe_url"), "credits": 0})
    if code == 401:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    raise HTTPException(status_code=503, detail="Credits could not be checked. Try again.")


def _record_unpaid_charge(
    *,
    request_id: str,
    username: str,
    action: str,
    last_error: str,
    attempts: int = 1,
) -> None:
    from app.database import get_session_factory
    from app.models import PendingCreditCharge

    now_dt = datetime.utcnow()
    db = get_session_factory()()
    try:
        row = PendingCreditCharge(
            request_id=request_id,
            username=username[:120],
            action=action[:120],
            model_id=None,
            status="pending",
            attempts=attempts,
            last_error=last_error[:500],
            created_at=now_dt,
            next_retry_at=now_dt + timedelta(seconds=_backoff_seconds(attempts)),
        )
        db.add(row)
        db.commit()
    finally:
        db.close()


SAME_PRESS_S = 120
_presses: dict = {}


def press_id(request: Request, action: str, username: str) -> str:
    """One id for one intended action. The app may send X-Request-Id; without it, the same person asking for the same
    file again within two minutes (a download that broke off, a second click) is the same press and is paid once."""
    sent = request.headers.get("x-request-id") or ""
    what = f"{username}|{action}|{request.method} {request.url.path}?{request.url.query}"
    if re.fullmatch(r"[A-Za-z0-9_\-]{8,64}", sent):
        return "press-" + hashlib.sha256(f"{what}|{sent}".encode()).hexdigest()[:40]
    now = time.time()
    with _lock:
        for k in [k for k, (at, _rid) in _presses.items() if now - at > SAME_PRESS_S]:
            del _presses[k]
        if what not in _presses:
            _presses[what] = (now, "press-" + secrets.token_hex(20))
        return _presses[what][1]


def charge_or_enqueue(request: Request, action: str, *, username: str = "", request_id: Optional[str] = None) -> bool:
    """Charge 1 credit after a route has already succeeded.

    If the account service is unreachable / times out / returns 5xx, do NOT fail the user's finished response:
    record the unpaid charge in pending_credit_charges so the background worker retries it with the same request_id.
    Returns True if charged immediately, False otherwise.
    """
    if not hosted():
        return True
    token = request.cookies.get(SESSION_COOKIE) or ""
    rid = request_id or secrets.token_hex(16)
    code, out = _post("/internal/usage", {"token": token, "app": "twin", "action": action[:120], "request_id": rid})
    if code == 200:
        return True
    detail = str(out.get("detail") or out.get("message") or "")
    if code in (401, 402, 409):
        logger.warning("credit_charge_rejected_after_success action=%s request_id=%s code=%s", action, rid, code)
        return False
    err = f"HTTP {code}: {detail}" if detail else f"HTTP {code}"
    try:
        _record_unpaid_charge(
            request_id=rid,
            username=username or "unknown",
            action=action,
            last_error=err,
            attempts=1,
        )
        logger.warning("credit_charge_queued_for_retry action=%s request_id=%s err=%s", action, rid, err)
    except Exception as exc:  # noqa: BLE001
        logger.error("credit_charge_queue_failed action=%s request_id=%s err=%s", action, rid, exc)
    return False


def enqueue_deferred_upload_charge(db, request: Request, username: str, model_id: int, action: str = "ifc upload"):
    """Record a deferred credit charge for an accepted IFC upload; charged by the worker only if conversion succeeds."""
    if not hosted():
        return None
    from app.models import PendingCreditCharge

    now_dt = datetime.utcnow()
    row = PendingCreditCharge(
        request_id=f"ifc-{model_id}-{secrets.token_hex(8)}",
        username=(username or "unknown")[:120],
        action=action[:120],
        model_id=model_id,
        status="deferred",
        attempts=0,
        last_error=None,
        created_at=now_dt,
        next_retry_at=now_dt,
    )
    db.add(row)
    return row


def charge_deferred_for_model(db, model_id: int, now_dt: Optional[datetime] = None) -> int:
    """Charge any deferred upload credit for a model whose background conversion just succeeded.

    Uses the row's stable request_id. Never raises: transient failures flip the row to status='pending' for retry.
    """
    if not hosted():
        return 0
    from app.models import PendingCreditCharge

    rows = (
        db.query(PendingCreditCharge)
        .filter(PendingCreditCharge.model_id == model_id, PendingCreditCharge.status == "deferred")
        .all()
    )
    if not rows:
        return 0
    now_dt = now_dt or datetime.utcnow()
    for row in rows:
        _attempt_pending_row(row, now_dt)
    return len(rows)


def cancel_deferred_for_model(db, model_id: int, reason: str = "conversion failed") -> int:
    """Cancel any deferred upload credit when IFC conversion fails so the user pays nothing."""
    if not hosted():
        return 0
    from app.models import PendingCreditCharge

    rows = (
        db.query(PendingCreditCharge)
        .filter(PendingCreditCharge.model_id == model_id, PendingCreditCharge.status == "deferred")
        .all()
    )
    if not rows:
        return 0
    for row in rows:
        row.status = "cancelled"
        row.last_error = (reason or "conversion failed")[:500]
    return len(rows)


def _attempt_pending_row(row, now_dt: datetime) -> None:
    """Send one charge attempt for a PendingCreditCharge row and update its status in place.

    T-037: charged by REA account id with the service key (/internal/usage-by-user); no user session token is
    stored or needed, so a conversion that finishes after the user signs out is still charged exactly once."""
    account_id = account_id_for_username(row.username)
    if not account_id:
        row.status = "failed"
        row.last_error = "no REA account id for this user"
        return
    code, out = _post(
        "/internal/usage-by-user",
        {"user_id": account_id, "app": "twin", "action": row.action[:120], "request_id": row.request_id},
    )
    row.attempts = (row.attempts or 0) + 1
    if code == 200:
        row.status = "charged"
        row.charged_at = now_dt
        row.last_error = None
        logger.info("credit_charge_settled action=%s request_id=%s attempts=%d", row.action, row.request_id, row.attempts)
        return
    detail = str(out.get("detail") or out.get("message") or "")
    err = f"HTTP {code}: {detail}" if detail else f"HTTP {code}"
    row.last_error = err[:500]
    if code in (401, 402, 404, 409) or row.attempts >= MAX_CHARGE_ATTEMPTS:
        row.status = "failed"
        logger.warning("credit_charge_failed_permanently action=%s request_id=%s err=%s", row.action, row.request_id, err)
        return
    row.status = "pending"
    row.next_retry_at = now_dt + timedelta(seconds=_backoff_seconds(row.attempts))
    logger.warning(
        "credit_charge_retry_scheduled action=%s request_id=%s attempts=%d next_retry_at=%s err=%s",
        row.action,
        row.request_id,
        row.attempts,
        row.next_retry_at.isoformat(),
        err,
    )


def retry_pending_charges(db=None, now_dt: Optional[datetime] = None) -> int:
    """Retry due unpaid credit charges in hosted mode. Sends zero DB writes when nothing is due or not hosted."""
    if not hosted():
        return 0
    from app.database import get_session_factory
    from app.models import PendingCreditCharge

    own_session = db is None
    if own_session:
        db = get_session_factory()()
    try:
        now_dt = now_dt or datetime.utcnow()
        due = (
            db.query(PendingCreditCharge)
            .filter(PendingCreditCharge.status == "pending", PendingCreditCharge.next_retry_at <= now_dt)
            .order_by(PendingCreditCharge.next_retry_at.asc(), PendingCreditCharge.id.asc())
            .all()
        )
        if not due:
            return 0
        for row in due:
            _attempt_pending_row(row, now_dt)
        db.commit()
        return len(due)
    finally:
        if own_session:
            db.close()


def _enough_for_queue(st: dict, username: str) -> None:
    """Uploads are paid when they are ready: the ones already waiting count, so a person cannot queue more than the credits cover."""
    left = st.get("credits") if isinstance(st, dict) else None
    if (st.get("subscription") or {}).get("active") or not isinstance(left, (int, float)) or not username:
        return
    from app.database import get_session_factory
    from app.models import PendingCreditCharge as P

    db = get_session_factory()()
    try:
        waiting = db.query(P).filter(P.username == username, P.status.in_(("deferred", "pending"))).count()
    finally:
        db.close()
    if waiting >= left > 0:
        raise HTTPException(status_code=402, detail={
            "message": f"{waiting} uploads are still being prepared and will use your last credits. Wait for them, or subscribe to upload more.",
            "subscribe_url": f"{account_url()}/pricing" if account_url() else None, "credits": left})


def charged(action: str, *, defer_charge: bool = False):
    """FastAPI dependency: Depends(charged('export boq')).

    In hosted mode (MT_HOSTED=1):
    1. Verifies the account can run (active subscription or credits > 0) without spending a credit.
    2. Acquires the process-wide single heavy-job slot, except for uploads, which wait in the job queue (503 + Retry-After: 30 if busy, no credit charged).
    3. Runs the route while tracking peak RSS.
    4. If defer_charge is False and the route succeeded, charges 1 credit (or queues a retry in
       pending_credit_charges if the account service is temporarily unavailable so the user keeps their 200 result).
       If defer_charge is True (IFC upload), the caller records a deferred charge for the worker to settle on success.
    In-house mode (MT_HOSTED unset) is a no-op.
    """
    def dep(request: Request):
        if not hosted():
            yield
            return
        st = check_can_afford(request)
        acct_user = username_for(st["user"]["id"]) if isinstance(st, dict) and (st.get("user") or {}).get("id") else ""
        if defer_charge:
            # An upload only writes the file to the disk. The heavy part runs later in the worker, one job at a time and with the
            # same slot, so several files (or several people) wait in the queue instead of being turned away.
            _enough_for_queue(st, acct_user)
            yield
            return
        if not _heavy_slot.acquire(blocking=False):
            raise HTTPException(
                status_code=503,
                detail=HEAVY_JOB_BUSY_MESSAGE,
                headers={"Retry-After": HEAVY_JOB_RETRY_AFTER},
            )
        t0 = time.monotonic()
        sampler = PeakRssSampler(include_children=False)
        succeeded = False
        try:
            yield
            succeeded = True
        finally:
            peak_mb = sampler.stop()
            end_mb = process_rss_mb(include_children=False)
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            try:
                if succeeded and not defer_charge:
                    charge_or_enqueue(request, action, username=acct_user, request_id=press_id(request, action, acct_user))
            finally:
                _heavy_slot.release()
                logger.info(
                    "heavy_job action=%s ok=%s rss_start_mb=%.1f rss_end_mb=%.1f rss_peak_mb=%.1f elapsed_ms=%.1f",
                    action,
                    succeeded,
                    sampler.start_mb,
                    end_mb,
                    peak_mb,
                    elapsed_ms,
                )
    return dep


def service_ok(request: Request) -> bool:
    key = request.headers.get("x-service-key") or ""
    return bool(service_key()) and hmac.compare_digest(key.encode(), service_key().encode())
