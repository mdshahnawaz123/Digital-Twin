"""Buyer / investor share links: one project, read-only, no account, until a date.

An editor makes a link for a guided tour, a flight to a unit, or the whole project. Behind it is a hidden viewer account
(username 'share:…', random password nobody knows, sign-in refused) that is a guest of that one project until the link
expires. Opening the link starts a session for that account. The firm guard makes such sessions read-only (GET only),
so no changes and no AI questions; the viewer role hides prices. Revoking ends the guest access and the sessions at once.
The token is shown once and stored as SHA-256.
"""
import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import hash_password, is_auth_enabled, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.models import Organisation, Project, ProjectGuest, ShareLink, Unit, User, UserSession
from app.tenancy import _signed_in, default_firm_id

router = APIRouter(tags=["share links"])
public_router = APIRouter(tags=["share links"])  # opening a link: no firm guard (a share session re-opening must work)

SHARE_PREFIX = "share:"
MAX_DAYS = 90
SESSION_HOURS = 12


def is_share_user(user: Optional[User]) -> bool:
    return bool(user is not None and (user.username or "").startswith(SHARE_PREFIX))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _base(request: Request) -> str:
    return (os.getenv("MT_PUBLIC_URL") or "").strip().rstrip("/") or str(request.base_url).rstrip("/")


def _reachable(base: str) -> bool:
    return not re.match(r"^https?://(127\.|localhost|\[::1\])", base)


def _state(link: ShareLink) -> str:
    if link.revoked_at:
        return "revoked"
    return "expired" if link.expires_at < datetime.utcnow() else "active"


def _out(link: ShareLink) -> dict:
    return {"id": link.id, "kind": link.kind, "target": link.target, "label": link.label, "expires_at": link.expires_at,
            "created_by": link.created_by, "created_at": link.created_at, "view_count": link.view_count,
            "last_viewed_at": link.last_viewed_at, "state": _state(link)}


class ShareCreate(BaseModel):
    kind: str = "project"  # project | tour | unit
    target: str = Field(default="", max_length=200)
    label: str = Field(default="", max_length=200)  # e.g. "Mr Khan – Unit 301"
    days: int = Field(default=14, ge=1, le=MAX_DAYS)


@router.post("/api/projects/{project_id}/share-links", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_link(project_id: int, req: ShareCreate, request: Request, db: Session = Depends(get_db),
                user=Depends(require_editor_or_admin)):
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    target = req.target.strip()
    if req.kind == "tour":
        from app import tours
        try:
            tours.get(project_id, target)
        except Exception:
            raise HTTPException(status_code=400, detail="That tour does not exist in this project")
    elif req.kind == "unit":
        if db.query(Unit).filter(Unit.project_id == project_id, Unit.unit_key == target).first() is None:
            raise HTTPException(status_code=400, detail=f"Unit '{target}' is not in this project's unit register")
    elif req.kind == "project":
        target = ""
    else:
        raise HTTPException(status_code=400, detail="Kind must be project, tour or unit")
    firm = p.org_id if p.org_id is not None else default_firm_id(db)
    firm_name = (db.get(Organisation, firm).name if db.get(Organisation, firm) else "firm")[:150]
    org_name = f"Share links: {firm_name}"
    org = db.query(Organisation).filter(Organisation.name == org_name).first()
    if org is None:
        org = Organisation(name=org_name, ai_enabled=False)
        db.add(org)
        db.flush()
    now = datetime.utcnow()
    expires = now + timedelta(days=req.days)
    share_user = User(username=f"{SHARE_PREFIX}{secrets.token_hex(8)}", password_hash=hash_password(secrets.token_urlsafe(32)),
                      role="viewer", org_id=org.id, created_at=now, failed_login_attempts=0, locked_until=None)
    db.add(share_user)
    db.flush()
    db.add(ProjectGuest(project_id=project_id, user_id=share_user.id, role="viewer", expires_at=expires,
                        invited_by=getattr(user, "id", None)))
    token = secrets.token_urlsafe(32)
    link = ShareLink(token_hash=_hash(token), project_id=project_id, user_id=share_user.id, kind=req.kind, target=target,
                     label=req.label.strip(), expires_at=expires, created_by=getattr(user, "username", "") or "", created_at=now)
    db.add(link)
    db.commit()
    db.refresh(link)
    base = _base(request)
    out = _out(link)
    out.update({"token": token, "url": f"{base}/#share={token}", "reachable": _reachable(base)})  # shown once
    return out


@router.get("/api/projects/{project_id}/share-links")
def list_links(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    base = _base(request)
    links = db.query(ShareLink).filter(ShareLink.project_id == project_id).order_by(ShareLink.id.desc()).all()
    return {"links": [_out(x) for x in links], "base": base, "reachable": _reachable(base)}


@router.delete("/api/projects/{project_id}/share-links/{link_id}", dependencies=[Depends(verify_csrf)])
def revoke_link(project_id: int, link_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    link = db.get(ShareLink, link_id)
    if link is None or link.project_id != project_id:  # link_id is not checked by the firm guard
        raise HTTPException(status_code=404, detail="Not found")
    if link.revoked_at is None:
        link.revoked_at = datetime.utcnow()
    db.query(ProjectGuest).filter(ProjectGuest.user_id == link.user_id).delete()
    db.query(UserSession).filter(UserSession.user_id == link.user_id).delete()
    db.commit()
    return {"status": "ok"}


class ShareOpen(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@public_router.post("/api/share/open")
def open_link(req: ShareOpen, response: Response, db: Session = Depends(get_db)):
    """Public: start a view-only session for a valid link (replaces any session in this browser)."""
    link = db.query(ShareLink).filter(ShareLink.token_hash == _hash(req.token)).first()
    now = datetime.utcnow()
    if link is None or link.revoked_at is not None or link.expires_at < now:
        raise HTTPException(status_code=404, detail="This link is not valid any more. Ask the sender for a new one.")
    link.view_count += 1
    link.last_viewed_at = now
    p = db.get(Project, link.project_id)
    org = db.get(Organisation, p.org_id) if p and p.org_id else None
    info = {"project_id": link.project_id, "kind": link.kind, "target": link.target, "label": link.label,
            "project": p.name if p else "", "firm": org.name if org else "", "expires_at": link.expires_at}
    if not is_auth_enabled():
        db.commit()
        return info
    expires = min(link.expires_at, now + timedelta(hours=SESSION_HOURS))
    sess = UserSession(id=secrets.token_hex(32), user_id=link.user_id, csrf_token=secrets.token_hex(32),
                       created_at=now, expires_at=expires)
    db.add(sess)
    db.commit()
    response.set_cookie(key="session_id", value=sess.id, httponly=True, samesite="strict", secure=False,
                        max_age=int((expires - now).total_seconds()), path="/")
    return info


@public_router.get("/api/share/me")
def share_me(request: Request, db: Session = Depends(get_db)):
    """For the screen: is this a share-link session, and for what. Never fails (false when not)."""
    _sess, user = _signed_in(request, db)
    if not is_share_user(user):
        return {"share": False}
    link = db.query(ShareLink).filter(ShareLink.user_id == user.id).first()
    if link is None:
        return {"share": False}
    p = db.get(Project, link.project_id)
    org = db.get(Organisation, p.org_id) if p and p.org_id else None
    return {"share": True, "project_id": link.project_id, "kind": link.kind, "target": link.target, "label": link.label,
            "project": p.name if p else "", "firm": org.name if org else "", "expires_at": link.expires_at}
