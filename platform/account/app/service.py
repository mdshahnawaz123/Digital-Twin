"""Accounts, web sessions and credits. Credit changes run in database transactions and are written to the ledger."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB

from .config import Settings
from .db import Audit, FreeGrant, Identity, Ledger, User, WebSession, aware, now
from .providers import Profile
from .security import random_token, sha256_hex

ACTIVE = ("active", "trialing")
GRACE = ("past_due", "canceled", "paused")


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


def subscription_active(u: User, at: Optional[datetime] = None) -> bool:
    at = at or now()
    if u.sub_status in ACTIVE:
        return True
    end = aware(u.sub_period_end)
    return u.sub_status in GRACE and end is not None and end > at


def status(u: User, s: Settings) -> dict:
    sub = subscription_active(u)
    return {
        "user": {"id": u.id, "email": u.email, "name": u.name},
        "credits": u.credits,
        "free_credits": s.free_credits,
        "subscription": {"active": sub, "status": u.sub_status, "period_end": aware(u.sub_period_end).isoformat() if u.sub_period_end else None},
        "plan": "subscription" if sub else ("credits" if u.credits > 0 else "none"),
        "can_run": sub or u.credits > 0,
        "admin": bool(u.email and u.email in s.admin_emails),
    }


def use_credit(db: DB, user: User, app: str, action: str, request_id: str) -> dict:
    """One heavy action. Subscribers: free (recorded with delta 0). Otherwise one credit, atomically.
    The same request_id is never charged twice (retries after a network error)."""
    prior = db.scalar(select(Ledger).where(Ledger.user_id == user.id, Ledger.request_id == request_id))
    if prior:
        return {"allowed": True, "charged": prior.delta != 0, "credits": user.credits, "repeat": True}
    if subscription_active(user):
        db.add(Ledger(user_id=user.id, delta=0, balance_after=user.credits, reason="subscription_use", app=app, action=action, request_id=request_id))
        return {"allowed": True, "charged": False, "credits": user.credits}
    res = db.execute(update(User).where(User.id == user.id, User.credits > 0).values(credits=User.credits - 1))
    if res.rowcount != 1:
        return {"allowed": False, "charged": False, "credits": 0, "reason": "no_credits"}
    db.refresh(user)
    db.add(Ledger(user_id=user.id, delta=-1, balance_after=user.credits, reason="action", app=app, action=action, request_id=request_id))
    return {"allowed": True, "charged": True, "credits": user.credits}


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
