"""Paddle Billing: checkout for the monthly plan, signed webhooks, customer portal.

Card details are entered on Paddle's checkout and never reach this server. Paddle is the merchant of record, so it
also collects and pays sales tax / VAT. Webhooks are accepted only with a valid Paddle-Signature
(HMAC-SHA256 over "<ts>:<raw body>" with the notification destination's secret) and a recent timestamp, and each
event is processed once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB

from .config import Settings
from .db import User, WebhookEvent, aware
from .service import audit


class BillingError(Exception):
    pass


def verify_signature(header: Optional[str], raw: bytes, secret: str, tolerance_s: int, now: Optional[float] = None) -> bool:
    if not header or not secret:
        return False
    parts = {}
    sigs = []
    for item in header.split(";"):
        k, _, v = item.partition("=")
        k, v = k.strip(), v.strip()
        if k == "h1":
            sigs.append(v)
        elif k:
            parts[k] = v
    ts = parts.get("ts")
    if not ts or not ts.isdigit() or not sigs:
        return False
    if abs((now or time.time()) - int(ts)) > tolerance_s:
        return False
    expected = hmac.new(secret.encode("utf-8"), ts.encode("ascii") + b":" + raw, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected.encode("ascii"), s.encode("utf-8", "replace")) for s in sigs)


def _headers(s: Settings) -> dict:
    if not s.paddle_api_key:
        raise BillingError("Payments are not set up on this server yet.")
    return {"Authorization": f"Bearer {s.paddle_api_key}", "Content-Type": "application/json"}


async def ensure_customer(http: httpx.AsyncClient, s: Settings, db: DB, user: User) -> Optional[str]:
    if user.paddle_customer_id or not user.email:
        return user.paddle_customer_id
    r = await http.post(f"{s.paddle_api_base}/customers", headers=_headers(s), json={"email": user.email, "name": user.name}, timeout=20)
    if r.status_code in (200, 201):
        user.paddle_customer_id = r.json()["data"]["id"]
        return user.paddle_customer_id
    # an existing Paddle customer with this email: Paddle names its id in the error detail
    try:
        detail = r.json().get("error", {}).get("detail", "")
    except ValueError:
        detail = ""
    import re
    m = re.search(r"ctm_[a-z0-9]+", detail or "")
    if m:
        user.paddle_customer_id = m.group(0)
    return user.paddle_customer_id


PLANS = ("monthly", "yearly")


async def checkout_url(http: httpx.AsyncClient, s: Settings, db: DB, user: User, plan: str = "monthly") -> str:
    if plan not in PLANS:
        raise BillingError("Unknown plan.")
    if plan == "yearly" and not s.yearly_offered:
        raise BillingError("The yearly plan is not available yet.")
    price_id = s.price_id_for(plan)
    if not price_id:
        raise BillingError("Payments are not set up on this server yet.")
    customer = await ensure_customer(http, s, db, user)
    body = {"items": [{"price_id": price_id, "quantity": 1}], "custom_data": {"user_id": user.id, "plan": plan}, "collection_mode": "automatic",
            "checkout": {"url": None}}
    if customer:
        body["customer_id"] = customer
    r = await http.post(f"{s.paddle_api_base}/transactions", headers=_headers(s), json=body, timeout=20)
    if r.status_code not in (200, 201):
        raise BillingError(f"Paddle did not create the checkout ({r.status_code}).")
    url = ((r.json().get("data") or {}).get("checkout") or {}).get("url")
    if not url:
        raise BillingError("Paddle returned no checkout link. Set a default payment link in Paddle (Checkout settings).")
    return url


async def portal_url(http: httpx.AsyncClient, s: Settings, user: User) -> str:
    if not user.paddle_customer_id:
        raise BillingError("No subscription to manage yet.")
    body = {"subscription_ids": [user.sub_id]} if user.sub_id else {}
    r = await http.post(f"{s.paddle_api_base}/customers/{user.paddle_customer_id}/portal-sessions", headers=_headers(s), json=body, timeout=20)
    if r.status_code not in (200, 201):
        raise BillingError(f"Paddle did not open the portal ({r.status_code}).")
    return r.json()["data"]["urls"]["general"]["overview"]


def _dt(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def handle_event(db: DB, event: dict) -> str:
    """Apply one verified Paddle event. Returns what happened (for logs and tests)."""
    eid, etype = event.get("event_id"), event.get("event_type", "")
    if not eid:
        return "ignored: no event id"
    try:
        with db.begin_nested():
            db.add(WebhookEvent(event_id=eid, event_type=etype))
            db.flush()
    except IntegrityError:
        return "duplicate"
    data = event.get("data") or {}
    uid = (data.get("custom_data") or {}).get("user_id")
    cust = data.get("customer_id")
    user = db.get(User, uid) if uid else None
    if user is None and cust:
        user = db.scalar(select(User).where(User.paddle_customer_id == cust))
    if user is None:
        audit(db, "webhook_unmatched", None, event=etype, event_id=eid)
        return "unmatched"
    if cust and not user.paddle_customer_id:
        user.paddle_customer_id = cust
    if etype.startswith("subscription."):
        occurred = _dt(event.get("occurred_at"))
        last = aware(user.sub_event_at)
        if occurred and last and occurred < last:
            return "stale"
        if user.sub_id and data.get("id") and data["id"] != user.sub_id and data.get("status") in ("canceled", "past_due", "paused") and user.sub_status in ("active", "trialing"):
            return "ignored: another subscription ended"        # an old one, while the current one is running
        user.sub_id = data.get("id") or user.sub_id
        user.sub_status = data.get("status") or user.sub_status
        period = data.get("current_billing_period") or {}
        end = _dt(period.get("ends_at"))
        sched = data.get("scheduled_change") or {}
        if user.sub_status == "canceled":
            end = _dt(data.get("canceled_at")) or end
        if end:
            user.sub_period_end = end
        elif sched.get("action") == "cancel":
            user.sub_period_end = _dt(sched.get("effective_at")) or user.sub_period_end
        if occurred:
            user.sub_event_at = occurred
        audit(db, "subscription", user.id, event=etype, status=user.sub_status)
        return f"subscription {user.sub_status}"
    if etype == "transaction.completed":
        audit(db, "payment", user.id, transaction=data.get("id"))
        return "payment recorded"
    return "ignored"


def parse(raw: bytes) -> dict:
    return json.loads(raw.decode("utf-8"))
