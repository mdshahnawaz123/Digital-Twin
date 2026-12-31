"""Paddle Billing: checkout for the monthly plan, signed webhooks, customer portal.

Card details are entered on Paddle's checkout and never reach this server. Paddle is the merchant of record, so it
also collects and pays sales tax / VAT. Webhooks are accepted only with a valid Paddle-Signature
(HMAC-SHA256 over "<ts>:<raw body>" with the notification destination's secret) and a recent timestamp, and each
event is processed once. No message of Paddle ever adds credits. When a message is late or lost, look_up() asks Paddle itself.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB

from .config import Settings
from .db import ClosedAccount, User, WebhookEvent, aware, now as utcnow
from .service import ACTIVE, LIVE, audit

log = logging.getLogger("account.billing")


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


async def _ask(http: httpx.AsyncClient, s: Settings, method: str, path: str, **kw) -> httpx.Response:
    """One request to Paddle. No answer is said in words, never raised as an internal error."""
    headers = _headers(s)
    try:
        return await http.request(method, f"{s.paddle_api_base}{path}", headers=headers, timeout=20, **kw)
    except httpx.HTTPError:
        raise BillingError("Paddle, our payment provider, does not answer at the moment.")


def _data(r: httpx.Response, what: str):
    try:
        d = r.json().get("data")
    except (ValueError, AttributeError):
        d = None
    if r.status_code not in (200, 201) or d is None:
        raise BillingError(f"Paddle did not {what} ({r.status_code}).")
    return d


async def ensure_customer(http: httpx.AsyncClient, s: Settings, db: DB, user: User) -> Optional[str]:
    if user.paddle_customer_id or not user.email:
        return user.paddle_customer_id
    r = await _ask(http, s, "POST", "/customers", json={"email": user.email, "name": user.name})
    if r.status_code in (200, 201):
        user.paddle_customer_id = _data(r, "make the customer")["id"]
        return user.paddle_customer_id
    # an existing Paddle customer with this email: Paddle names its id in the error detail
    try:
        detail = r.json().get("error", {}).get("detail", "")
    except ValueError:
        detail = ""
    m = re.search(r"ctm_[a-z0-9]+", detail or "")
    if m:
        user.paddle_customer_id = m.group(0)
    return user.paddle_customer_id


PLANS = ("monthly", "yearly")
PAID = ("paid", "completed", "billed")
OPEN = ("draft", "ready")


def _forget_checkout(user: User) -> None:
    user.checkout_txn = user.checkout_url = user.checkout_plan = user.checkout_at = None


async def transaction(http: httpx.AsyncClient, s: Settings, txn: str) -> dict:
    return _data(await _ask(http, s, "GET", f"/transactions/{txn}"), "find the checkout")


async def drop_checkout(http: httpx.AsyncClient, s: Settings, user: User) -> str:
    """The checkout that was opened and not paid can no longer be paid. Gives its state at Paddle; a paid one is left alone."""
    if not user.checkout_txn:
        return "none"
    st = (await transaction(http, s, user.checkout_txn)).get("status") or ""
    if st in OPEN:
        _data(await _ask(http, s, "PATCH", f"/transactions/{user.checkout_txn}", json={"status": "canceled"}), "end the earlier checkout")
        st = "canceled"
    if st not in PAID:
        _forget_checkout(user)
    return st


async def checkout_url(http: httpx.AsyncClient, s: Settings, db: DB, user: User, plan: str = "monthly") -> str:
    """The address of the payment form. An open checkout of the same plan is used again; one of the other plan is ended first, so
    that two can never be paid. "" when Paddle knows of a payment or a subscription already: nothing new is opened then."""
    if plan not in PLANS:
        raise BillingError("Unknown plan.")
    if plan == "yearly" and not s.yearly_offered:
        raise BillingError("The yearly plan is not available yet.")
    price_id = s.price_id_for(plan)
    if not price_id:
        raise BillingError("Payments are not set up on this server yet.")
    if user.checkout_txn:
        st = (await transaction(http, s, user.checkout_txn)).get("status")
        if st in PAID:
            await look_up(http, s, db, user)
            return ""
        if st in OPEN and user.checkout_plan == plan and user.checkout_url:
            return user.checkout_url
        await drop_checkout(http, s, user)
    if user.paddle_customer_id:
        running = await live_subscriptions(http, s, user)
        if running:                    # its message never reached us
            apply_subscription(db, user, running[0], _dt(running[0].get("updated_at")), "looked up")
            return ""
    customer = await ensure_customer(http, s, db, user)
    body = {"items": [{"price_id": price_id, "quantity": 1}], "custom_data": {"user_id": user.id, "plan": plan}, "collection_mode": "automatic",
            "checkout": {"url": None}}
    if customer:
        body["customer_id"] = customer
    data = _data(await _ask(http, s, "POST", "/transactions", json=body), "create the checkout")
    url = (data.get("checkout") or {}).get("url")
    if not url:
        raise BillingError("Paddle returned no checkout link. Set a default payment link in Paddle (Checkout settings).")
    user.checkout_txn, user.checkout_url, user.checkout_plan, user.checkout_at = data.get("id"), url, plan, utcnow()
    return url


async def portal_url(http: httpx.AsyncClient, s: Settings, user: User, to: str = "") -> str:
    """Paddle's own page for the subscription. to="card": straight to a new card, when Paddle offers that address."""
    if not user.paddle_customer_id:
        raise BillingError("No subscription to manage yet.")
    body = {"subscription_ids": [user.sub_id]} if user.sub_id else {}
    urls = _data(await _ask(http, s, "POST", f"/customers/{user.paddle_customer_id}/portal-sessions", json=body), "open the portal")["urls"]
    own = next((u for u in urls.get("subscriptions") or [] if u.get("id") == user.sub_id), {})
    return (own.get("update_subscription_payment_method") if to == "card" else None) or urls["general"]["overview"]


async def live_subscriptions(http: httpx.AsyncClient, s: Settings, user: User) -> list[dict]:
    """The subscriptions of this customer that Paddle can still charge, or start to charge again."""
    if not user.paddle_customer_id:
        return []
    found = _data(await _ask(http, s, "GET", "/subscriptions", params={"customer_id": user.paddle_customer_id, "status": ",".join(LIVE), "per_page": 50}), "list the subscriptions")
    return [d for d in found if d.get("status") in LIVE]


async def cancel_now(http: httpx.AsyncClient, s: Settings, sub_id: str) -> None:
    """Only for a subscription whose account was deleted."""
    _data(await _ask(http, s, "POST", f"/subscriptions/{sub_id}/cancel", json={"effective_from": "immediately"}), "cancel the subscription")


async def look_up(http: httpx.AsyncClient, s: Settings, db: DB, user: User) -> None:
    """Asks Paddle how things stand, for when one of its messages is late or was lost."""
    if user.checkout_txn:
        t = await transaction(http, s, user.checkout_txn)
        if t.get("customer_id") and not user.paddle_customer_id:
            user.paddle_customer_id = t["customer_id"]
        if t.get("status") in PAID and t.get("subscription_id"):
            user.sub_id = t["subscription_id"]
        elif t.get("status") not in (*PAID, *OPEN):
            _forget_checkout(user)
    if user.sub_id:
        d = _data(await _ask(http, s, "GET", f"/subscriptions/{user.sub_id}"), "find the subscription")
        apply_subscription(db, user, d, _dt(d.get("updated_at")), "looked up")


def overdue(user: User) -> bool:
    """A message of Paddle should have come by now."""
    t = utcnow()
    late = [aware(user.sub_period_end), aware(user.sub_cancel_at)]
    return bool(user.checkout_txn) or user.sub_status in ("active", "trialing") and any(d and d + timedelta(hours=1) < t for d in late)


def _dt(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        return aware(datetime.fromisoformat(v.replace("Z", "+00:00")))
    except ValueError:
        return None


def apply_subscription(db: DB, user: User, data: dict, occurred: Optional[datetime], source: str) -> str:
    """Takes over the state of a subscription as Paddle gives it. Doing it twice changes nothing more."""
    last = aware(user.sub_event_at)
    asked = source == "looked up"                 # Paddle's answer to a question is how things are now; a message can be late
    if occurred and last and occurred < last and not asked:
        return "stale"
    if user.sub_id and data.get("id") and data["id"] != user.sub_id and data.get("status") not in ACTIVE and user.sub_status in LIVE:
        return "ignored: another subscription ended"        # an old one, while the current one is running
    was = (user.sub_id, user.sub_status, aware(user.sub_period_end), aware(user.sub_cancel_at))
    user.sub_id = data.get("id") or user.sub_id
    user.sub_status = data.get("status") or user.sub_status
    end = _dt((data.get("current_billing_period") or {}).get("ends_at"))
    sched = data.get("scheduled_change") or {}
    user.sub_cancel_at = (_dt(sched.get("effective_at")) or end or aware(user.sub_period_end)) if sched.get("action") == "cancel" and user.sub_status in LIVE else None
    if user.sub_status == "canceled":
        end = _dt(data.get("canceled_at")) or end
    user.sub_period_end = end or user.sub_cancel_at or user.sub_period_end
    if occurred and not (last and occurred < last):
        user.sub_event_at = occurred
    if user.sub_status in LIVE:
        _forget_checkout(user)
    if was != (user.sub_id, user.sub_status, aware(user.sub_period_end), aware(user.sub_cancel_at)):
        audit(db, "subscription", user.id, source=source, status=user.sub_status, ends=user.sub_cancel_at)
    return f"subscription {user.sub_status}"


def handle_event(db: DB, event: dict) -> str:
    """Apply one verified Paddle event. Returns what happened (for logs and tests). "closed: <id>": a subscription of a deleted
    account is running; the caller cancels it at Paddle, and answers with an error when that fails, so that Paddle sends it again."""
    eid, etype = event.get("event_id"), event.get("event_type", "")
    if not eid:
        return "ignored: no event id"
    if db.get(WebhookEvent, eid):
        return "duplicate"
    data = event.get("data") or {}
    uid = (data.get("custom_data") or {}).get("user_id")
    cust = data.get("customer_id")
    user = db.get(User, uid) if uid else None
    closed = db.get(ClosedAccount, uid) if uid and user is None else None
    if user is None and closed is None and cust:
        user = db.scalar(select(User).where(User.paddle_customer_id == cust))
        closed = db.scalar(select(ClosedAccount).where(ClosedAccount.paddle_customer_id == cust)) if user is None else None
    if user is None and closed is None:         # not noted as done: Paddle can send it again once the account is known
        log.warning("A message of Paddle fits no account: %s %s", etype, eid)
        return "unmatched"
    # in the same transaction as what follows. Not in a savepoint: with SQLite that would be kept even when the rest fails,
    # and the repeat of Paddle would be taken for done
    try:
        db.add(WebhookEvent(event_id=eid, event_type=etype))
        db.flush()
    except IntegrityError:           # the same message at the same moment
        db.rollback()
        return "duplicate"
    if closed is not None:
        if etype.startswith("subscription.") and data.get("status") in LIVE and data.get("id"):
            return f"closed: {data['id']}"
        if etype == "transaction.completed":
            log.error("PAID AFTER DELETION: transaction %s belongs to a deleted account. Refund it in Paddle.", data.get("id"))
            return "closed account paid"
        return "ignored: deleted account"
    if cust and not user.paddle_customer_id:
        user.paddle_customer_id = cust
    if etype.startswith("subscription."):
        return apply_subscription(db, user, data, _dt(event.get("occurred_at")), etype)
    if etype == "transaction.completed":
        audit(db, "payment", user.id, transaction=data.get("id"))
        if data.get("subscription_id") and user.sub_status not in LIVE:
            return f"paid: {data['subscription_id']}"          # the caller looks the subscription up, in case its own message is lost
        return "payment recorded"
    return "ignored"


def parse(raw: bytes) -> dict:
    return json.loads(raw.decode("utf-8"))
