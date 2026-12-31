"""Accounts, web sessions and credits. Credit changes run in database transactions and are written to the ledger."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB

from .config import Settings
from .db import Audit, ClosedAccount, FreeGrant, Identity, Ledger, PastGrant, User, WebSession, aware, now
from .plans import credits_for
from .providers import Profile
from .security import keyed_hash, random_token, sha256_hex

ACTIVE = ("active", "trialing")
GRACE = ("past_due", "canceled", "paused")
LIVE = (*ACTIVE, "past_due", "paused")       # Paddle can still charge, or start to charge again


def audit(db: DB, action: str, user_id: Optional[str] = None, ip: Optional[str] = None, **detail) -> None:
    db.add(Audit(user_id=user_id, action=action, ip=ip, detail=json.dumps(detail, default=str) if detail else None))


def norm_email(e: Optional[str]) -> Optional[str]:
    return e.strip().lower() if e and "@" in e else None


def upsert_user(db: DB, p: Profile, ip: Optional[str] = None) -> User:
    """The account for this provider identity: found, linked by a verified email, or created."""
    ident = db.scalar(select(Identity).where(Identity.provider == p.provider, Identity.subject == p.subject))
    email = norm_email(p.email)
    if ident:
        user = db.get(User, ident.user_id)
        ident.last_login, ident.email, ident.email_verified = now(), email, p.email_verified
        if p.email_verified and email and not user.email and not db.scalar(select(User).where(User.email == email)):
            user.email = email
        audit(db, "sign_in", user.id, ip, provider=p.provider)
        return user
    user = db.scalar(select(User).where(User.email == email)) if (p.email_verified and email) else None
    if user is None:
        taken = bool(email) and db.scalar(select(User).where(User.email == email)) is not None
        user = User(email=email if (p.email_verified and not taken) else None, name=(p.name or "")[:200] or None)
        db.add(user)
        db.flush()
        audit(db, "account_created", user.id, ip, provider=p.provider)
    else:
        audit(db, "identity_linked", user.id, ip, provider=p.provider)
    db.add(Identity(user_id=user.id, provider=p.provider, subject=p.subject, email=email, email_verified=p.email_verified, last_login=now()))
    db.flush()
    return user


def grant_free(db: DB, s: Settings, user: User, device_id: str) -> int:
    """The free credits: once per account, for at most N accounts per browser/device. Returns credits added."""
    if user.free_granted or s.free_credits <= 0:
        return 0
    used = db.scalar(select(func.count()).select_from(FreeGrant).where(FreeGrant.device_id == device_id)) or 0
    if used >= s.max_free_per_device:
        audit(db, "free_grant_refused", user.id, reason="device limit")
        return 0
    if had_free_before(db, s, user):
        audit(db, "free_grant_refused", user.id, reason="earlier account")
        return 0
    try:
        with db.begin_nested():
            db.add(FreeGrant(user_id=user.id, device_id=device_id))
            db.flush()
    except IntegrityError:
        return 0
    db.execute(update(User).where(User.id == user.id).values(credits=User.credits + s.free_credits, free_granted=True))
    db.refresh(user)
    db.add(Ledger(user_id=user.id, delta=s.free_credits, balance_after=user.credits, reason="free_grant"))
    audit(db, "free_grant", user.id, credits=s.free_credits)
    return s.free_credits


def _grant_marks(db: DB, s: Settings, user: User) -> list[str]:
    return [keyed_hash(s.service_key, f"free:{i.provider}:{i.subject}") for i in db.scalars(select(Identity).where(Identity.user_id == user.id))]


def had_free_before(db: DB, s: Settings, user: User) -> bool:
    """One of this person's sign-ins already had free credits with an account that was deleted since."""
    marks = _grant_marks(db, s, user)
    return bool(marks) and db.scalar(select(PastGrant.hash).where(PastGrant.hash.in_(marks))) is not None


def erase_account(db: DB, s: Settings, user: User) -> None:
    """Everything the account service holds about a person goes. What stays is said on the privacy page: a keyed hash of each sign-in
    that had free credits, the account number with the numbers at Paddle, and the number of the browser without the account."""
    uid = user.id
    if user.free_granted or had_free_before(db, s, user):
        for mark in _grant_marks(db, s, user):
            if db.get(PastGrant, mark) is None:
                db.add(PastGrant(hash=mark))
    db.merge(ClosedAccount(user_id=uid, paddle_customer_id=user.paddle_customer_id, sub_id=user.sub_id, closed_at=now()))
    for grant in db.scalars(select(FreeGrant).where(FreeGrant.user_id == uid)):
        grant.user_id = "gone" + random_token(18)[:28]
    for table in (Identity, WebSession, Ledger, Audit):
        db.query(table).filter(table.user_id == uid).delete()
    if user.email:         # notes of an admin's own actions on other accounts
        for row in db.scalars(select(Audit).where(Audit.detail.contains(user.email))):
            row.detail = row.detail.replace(user.email, "deleted account")
    db.flush()
    db.delete(user)
    db.flush()


def host_header(s: Settings, internal: str) -> dict:
    """The Host header of the app at this internal address (http://spacio:8080 -> spacio.example.com).
    ArchiTwin Concept answers only to its public name, so without it the deletion of cloud projects is refused."""
    name = (urlsplit(internal).hostname or "").split(".")[0]
    return next(({"Host": urlsplit(o).netloc} for o in s.app_origins if (urlsplit(o).hostname or "").split(".")[0] == name), {})


def subscription_state(u: User) -> str:
    """none | active | ending (cancelled, runs until ends_at) | past_due (a payment failed) | paused | ended"""
    if u.sub_status in ACTIVE:
        return "ending" if u.sub_cancel_at else "active"
    return {"past_due": "past_due", "paused": "paused", "canceled": "ended"}.get(u.sub_status, "none")


def subscription_active(u: User, at: Optional[datetime] = None) -> bool:
    at = at or now()
    if u.sub_status in ACTIVE:       # a day of patience when Paddle's word about the end is late
        return u.sub_cancel_at is None or aware(u.sub_cancel_at) + timedelta(days=1) > at
    end = aware(u.sub_period_end)
    return u.sub_status in GRACE and end is not None and end > at


def status(u: User, s: Settings) -> dict:
    sub = subscription_active(u)
    return {
        "user": {"id": u.id, "email": u.email, "name": u.name},
        "credits": u.credits,
        "free_credits": s.free_credits,
        "subscription": {"active": sub, "status": u.sub_status, "period_end": aware(u.sub_period_end).isoformat() if u.sub_period_end else None,
                         "state": subscription_state(u), "live": u.sub_status in LIVE, "ends_at": aware(u.sub_cancel_at).isoformat() if u.sub_cancel_at else None},
        "plan": "subscription" if sub else ("credits" if u.credits > 0 else "none"),
        "can_run": sub or u.credits > 0,
        "admin": bool(u.email and u.email in s.admin_emails),
    }


def _undone_id(request_id: str) -> str:
    return "undo-" + sha256_hex(request_id)[:48]


def _settled(db: DB, user: User, app: str, action: str, request_id: str) -> Optional[dict]:
    """The answer to a request id that was seen before, or None for a new one."""
    prior = db.scalar(select(Ledger).where(Ledger.user_id == user.id, Ledger.request_id == request_id))
    if not prior:
        return None
    if prior.reason == "void" or db.scalar(select(Ledger.id).where(Ledger.user_id == user.id, Ledger.request_id == _undone_id(request_id))):
        return {"allowed": False, "charged": False, "credits": user.credits, "reason": "cancelled"}
    if (prior.app, prior.action) != (app, action):
        return {"allowed": False, "charged": False, "credits": user.credits, "reason": "other_action"}
    return {"allowed": True, "charged": prior.delta != 0, "credits": user.credits, "repeat": True}


def use_credit(db: DB, user: User, app: str, action: str, request_id: str) -> dict:
    """One heavy action. Subscribers: free (recorded with delta 0). Otherwise its price from plans.py, atomically.
    The same request_id is never charged twice (retries after a network error, or two at the same moment)."""
    seen = _settled(db, user, app, action, request_id)
    if seen:
        return seen
    price = credits_for(app, action)
    try:
        with db.begin_nested():
            free = subscription_active(user) or price <= 0
            if not free:
                res = db.execute(update(User).where(User.id == user.id, User.credits >= price).values(credits=User.credits - price))
                if res.rowcount != 1:
                    db.refresh(user)
                    return {"allowed": False, "charged": False, "credits": user.credits, "needed": price, "reason": "no_credits"}
                db.refresh(user)
            db.add(Ledger(user_id=user.id, delta=0 if free else -price, balance_after=user.credits, reason="subscription_use" if free else "action",
                          app=app, action=action, request_id=request_id))
            db.flush()
    except IntegrityError:           # the same request arrived twice at the same moment: the other one counts
        db.refresh(user)
        return _settled(db, user, app, action, request_id) or {"allowed": False, "charged": False, "credits": user.credits, "reason": "busy"}
    return {"allowed": True, "charged": not free, "credits": user.credits}


def undo_credit(db: DB, user: User, request_id: str, note: str = "") -> dict:
    """The work of this request failed: its credits come back, once. A request that has not arrived yet is
    marked, so that it is not charged when it does arrive later."""
    prior = db.scalar(select(Ledger).where(Ledger.user_id == user.id, Ledger.request_id == request_id))
    back = 0
    try:
        with db.begin_nested():
            if prior is None:
                db.add(Ledger(user_id=user.id, delta=0, balance_after=user.credits, reason="void", request_id=request_id, note=note[:300]))
            elif prior.reason in ("action", "subscription_use"):
                back = max(0, -prior.delta)
                db.add(Ledger(user_id=user.id, delta=back, balance_after=user.credits + back, reason="refund", app=prior.app, action=prior.action,
                              request_id=_undone_id(request_id), note=note[:300]))
            db.flush()
            if back:
                db.execute(update(User).where(User.id == user.id).values(credits=User.credits + back))
    except IntegrityError:           # given back already, or the charge arrived at this very moment
        db.refresh(user)
        again = db.scalar(select(Ledger).where(Ledger.user_id == user.id, Ledger.request_id == request_id))
        if prior is None and again is not None and again.reason != "void":
            return undo_credit(db, user, request_id, note)
        return {"refunded": 0, "credits": user.credits, "repeat": True}
    db.refresh(user)
    return {"refunded": back, "credits": user.credits}


def admin_adjust(db: DB, user: User, delta: int, note: str, by: str) -> int:
    new = max(0, user.credits + delta)
    db.execute(update(User).where(User.id == user.id).values(credits=new))
    db.refresh(user)
    db.add(Ledger(user_id=user.id, delta=delta, balance_after=user.credits, reason="admin", note=(note or "")[:300]))
    audit(db, "admin_credits", user.id, by=by, delta=delta, note=note)
    return user.credits


# ------------------------------------------------------------------ web sessions (opaque cookie, stored as a hash)
def create_session(db: DB, s: Settings, user: User, device_id: str, user_agent: Optional[str]) -> str:
    token = random_token(32)
    db.add(WebSession(user_id=user.id, token_hash=sha256_hex(token), device_id=device_id, user_agent=(user_agent or "")[:200] or None,
                      expires_at=now() + timedelta(days=s.session_days)))
    return token


def lookup_session(db: DB, s: Settings, token: Optional[str], touch: bool = True) -> Optional[tuple[WebSession, User]]:
    """A valid session: not revoked, not expired, not older than the absolute limit, account not disabled.
    Each use slides the expiry forward (at most once an hour)."""
    if not token or len(token) > 200:
        return None
    sess = db.scalar(select(WebSession).where(WebSession.token_hash == sha256_hex(token)))
    if not sess or sess.revoked_at is not None:
        return None
    t = now()
    if aware(sess.expires_at) <= t or aware(sess.created_at) + timedelta(days=s.session_max_days) <= t:
        return None
    user = db.get(User, sess.user_id)
    if not user or user.disabled:
        return None
    if touch and t - aware(sess.last_seen) > timedelta(hours=1):
        sess.last_seen = t
        sess.expires_at = min(t + timedelta(days=s.session_days), aware(sess.created_at) + timedelta(days=s.session_max_days))
        db.commit()
    return sess, user


def revoke_user_sessions(db: DB, user_id: str) -> None:
    db.execute(update(WebSession).where(WebSession.user_id == user_id, WebSession.revoked_at.is_(None)).values(revoked_at=now()))
