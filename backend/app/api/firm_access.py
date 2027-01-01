"""Platform F2 step 2: firm memberships, project guests and one-time invitations.

- A person has one HOME firm (users.org_id, with their account role) and may be a MEMBER of other firms, with a role in
  each. They switch the firm they work in with POST /api/me/firm.
- A GUEST is invited to one project only, as viewer or editor (never admin), optionally until a date.
- An invitation is a one-time link: the token is shown once to the admin who made it and stored only as a SHA-256 hash;
  it expires after 7 days and can be used once.
"""
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.account_link import account_id_for_username
from app.auth import hash_password, require_admin, require_authenticated, verify_csrf
from app.database import get_db
from app.models import Invitation, Membership, Organisation, Project, ProjectGuest, User, UserSession
from app.tenancy import (
    GUEST_ROLES,
    _signed_in,
    active_firm_id,
    caller_firm_id,
    default_firm_id,
    role_in_firm,
    user_firm_id,
)

router = APIRouter(tags=["firm access"])

INVITE_DAYS = 7
MEMBER_ROLES = ("admin", "editor", "viewer")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _firm(request: Request, db: Session) -> int:
    f = caller_firm_id(request, db)
    return f if f is not None else default_firm_id(db)


def _me(request: Request, db: Session):
    sess, user = _signed_in(request, db)
    if user is None:
        raise HTTPException(status_code=400, detail="Sign-in is needed for this")
    return sess, user


# ---------------------------------------------------------------- my firms
@router.get("/api/me/firms")
def my_firms(request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """The firms I can work in (home firm first), my role in each, and which one is active."""
    sess, user = _me(request, db)
    home = user_firm_id(db, user)
    ids = [home] + [m.org_id for m in db.query(Membership).filter(Membership.user_id == user.id).order_by(Membership.org_id)
                    if m.org_id != home]
    active = active_firm_id(db, user, sess)
    out = []
    for fid in ids:
        org = db.get(Organisation, fid)
        if org is None:
            continue
        out.append({"id": fid, "name": org.name, "role": role_in_firm(db, user, fid), "home": fid == home, "active": fid == active})
    return {"firms": out, "active_firm_id": active}


class SwitchFirm(BaseModel):
    org_id: int


@router.post("/api/me/firm", dependencies=[Depends(verify_csrf)])
def switch_firm(req: SwitchFirm, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Work in another firm I belong to (for this sign-in only)."""
    sess, user = _me(request, db)
    role = role_in_firm(db, user, req.org_id)
    if role is None:
        raise HTTPException(status_code=404, detail="Not found")
    sess.active_org_id = None if req.org_id == user_firm_id(db, user) else req.org_id
    db.commit()
    return {"active_firm_id": req.org_id, "role": role}


@router.get("/api/people")
def people(request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """{sign-in name: the person's name} for the people of my active firm and the guests of its projects. On the web version the
    sign-in name is an account number, which says nothing on an issue or in a list."""
    firm = caller_firm_id(request, db)
    if firm is None:
        return {}
    guests = db.query(ProjectGuest.user_id).join(Project, Project.id == ProjectGuest.project_id).filter(Project.org_id == firm)
    members = db.query(Membership.user_id).filter(Membership.org_id == firm)
    users = db.query(User).filter((User.org_id == firm) | User.id.in_(members) | User.id.in_(guests)).all()
    out = {}
    for u in users:
        account = account_id_for_username(u.username)
        home = db.get(Organisation, u.org_id) if account and u.org_id else None
        tail = f" ({account[:8]})" if account else ""
        if home and home.name.endswith(tail):      # a new account's own firm carries the person's name
            out[u.username] = home.name[: -len(tail)]
    return out


# ---------------------------------------------------------------- members of my firm (from other firms)
@router.get("/api/firm/members")
def list_members(request: Request, db: Session = Depends(get_db), _a=Depends(require_admin)):
    """People from other firms who are members of my active firm."""
    firm = _firm(request, db)
    rows = db.query(Membership).filter(Membership.org_id == firm).order_by(Membership.id).all()
    out = []
    for m in rows:
        u = db.get(User, m.user_id)
        if u is not None:
            home = db.get(Organisation, user_firm_id(db, u))
            out.append({"id": m.id, "user_id": u.id, "username": u.username, "role": m.role,
                        "home_firm": home.name if home else "", "created_at": m.created_at})
    return out


@router.delete("/api/firm/members/{member_id}", dependencies=[Depends(verify_csrf)])
def remove_member(member_id: int, request: Request, db: Session = Depends(get_db), _a=Depends(require_admin)):
    """Remove a member from my firm. Their own account (in their home firm) is not touched."""
    m = db.get(Membership, member_id)
    if m is None or m.org_id != _firm(request, db):
        raise HTTPException(status_code=404, detail="Not found")
    db.query(UserSession).filter(UserSession.user_id == m.user_id, UserSession.active_org_id == m.org_id).update(
        {UserSession.active_org_id: None})
    db.delete(m)
    db.commit()
    return {"status": "ok"}


# ---------------------------------------------------------------- project guests
@router.get("/api/projects/{project_id}/guests")
def list_guests(project_id: int, request: Request, db: Session = Depends(get_db), _a=Depends(require_admin)):
    """Guests of one of my firm's projects."""
    _own_project(request, db, project_id)
    now = datetime.utcnow()
    out = []
    for g in db.query(ProjectGuest).filter(ProjectGuest.project_id == project_id).order_by(ProjectGuest.id):
        u = db.get(User, g.user_id)
        if u is not None and not u.username.startswith("share:"):  # share links are listed under Share with buyers
            out.append({"user_id": u.id, "username": u.username, "role": g.role, "expires_at": g.expires_at,
                        "expired": bool(g.expires_at and g.expires_at < now), "created_at": g.created_at})
    return out


@router.delete("/api/projects/{project_id}/guests/{guest_user_id}", dependencies=[Depends(verify_csrf)])
def remove_guest(project_id: int, guest_user_id: int, request: Request, db: Session = Depends(get_db),
                 _a=Depends(require_admin)):
    _own_project(request, db, project_id)
    g = db.query(ProjectGuest).filter(ProjectGuest.project_id == project_id, ProjectGuest.user_id == guest_user_id).first()
    if g is None:
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(g)
    db.commit()
    return {"status": "ok"}


def _own_project(request: Request, db: Session, project_id: int) -> Project:
    """The project must belong to my active firm (a guest admin does not exist, but be explicit)."""
    p = db.get(Project, project_id)
    if p is None or (p.org_id if p.org_id is not None else default_firm_id(db)) != _firm(request, db):
        raise HTTPException(status_code=404, detail="Not found")
    return p


# ---------------------------------------------------------------- invitations
class InviteCreate(BaseModel):
    kind: str = "member"  # member | guest
    role: str = "viewer"
    project_id: Optional[int] = None  # required for a guest
    guest_days: Optional[int] = Field(default=None, ge=1, le=3650)  # guest access ends after this many days
    note: str = Field(default="", max_length=200)


def _invite_out(inv: Invitation, db: Session) -> dict:
    now = datetime.utcnow()
    state = "accepted" if inv.accepted_at else ("expired" if inv.expires_at < now else "open")
    p = db.get(Project, inv.project_id) if inv.project_id else None
    return {"id": inv.id, "kind": inv.kind, "role": inv.role, "project_id": inv.project_id,
            "project_name": p.name if p else None, "guest_days": inv.guest_days,
            "note": inv.note, "expires_at": inv.expires_at, "created_at": inv.created_at, "state": state}


@router.post("/api/firm/invitations", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_invitation(req: InviteCreate, request: Request, db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Make a one-time invitation link. The token is returned ONCE and never stored."""
    firm = _firm(request, db)
    if req.kind == "member":
        if req.role not in MEMBER_ROLES:
            raise HTTPException(status_code=400, detail="Role must be admin, editor or viewer")
        if req.project_id is not None or req.guest_days is not None:
            raise HTTPException(status_code=400, detail="A member invitation has no project or guest days")
    elif req.kind == "guest":
        if req.role not in GUEST_ROLES:
            raise HTTPException(status_code=400, detail="A guest can be viewer or editor only")
        if req.project_id is None:
            raise HTTPException(status_code=400, detail="A guest invitation needs a project")
        _own_project(request, db, req.project_id)
    else:
        raise HTTPException(status_code=400, detail="Kind must be member or guest")
    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    inv = Invitation(token_hash=_hash(token), org_id=firm, kind=req.kind, role=req.role, project_id=req.project_id,
                     guest_days=req.guest_days, note=req.note, expires_at=now + timedelta(days=INVITE_DAYS),
                     created_by=admin.id if admin is not None else None, created_at=now)
    db.add(inv)
    db.commit()
    db.refresh(inv)
    out = _invite_out(inv, db)
    out["token"] = token  # shown once
    return out


@router.get("/api/firm/invitations")
def list_invitations(request: Request, db: Session = Depends(get_db), _a=Depends(require_admin)):
    firm = _firm(request, db)
    return [_invite_out(i, db) for i in db.query(Invitation).filter(Invitation.org_id == firm).order_by(Invitation.id.desc())]


@router.delete("/api/firm/invitations/{invitation_id}", dependencies=[Depends(verify_csrf)])
def cancel_invitation(invitation_id: int, request: Request, db: Session = Depends(get_db), _a=Depends(require_admin)):
    inv = db.get(Invitation, invitation_id)
    if inv is None or inv.org_id != _firm(request, db):
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(inv)
    db.commit()
    return {"status": "ok"}


class InviteAccept(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    username: Optional[str] = Field(default=None, max_length=100)  # new accounts only
    password: Optional[str] = Field(default=None, max_length=200)


@router.post("/api/invitations/accept")
def accept_invitation(req: InviteAccept, request: Request, db: Session = Depends(get_db)):
    """Use an invitation. Signed in: it is added to your account (send the CSRF header). Not signed in: give a new
    username and password; a new guest gets a personal firm of their own, so they never land in someone's firm."""
    now = datetime.utcnow()
    inv = db.query(Invitation).filter(Invitation.token_hash == _hash(req.token)).first()
    if inv is None or inv.accepted_at is not None or inv.expires_at < now:
        raise HTTPException(status_code=400, detail="This invitation is not valid or has expired")

    sess, user = _signed_in(request, db)
    if user is not None:
        token = request.headers.get("X-CSRF-Token") or request.headers.get("x-csrf-token")
        if not token or token != sess.csrf_token:
            raise HTTPException(status_code=403, detail="Invalid or missing CSRF token")
    else:
        username = (req.username or "").strip()
        if not username or not req.password:
            raise HTTPException(status_code=400, detail="Sign in first, or choose a username and password")
        if ":" in username:
            raise HTTPException(status_code=400, detail="A username cannot contain ':'")
        if len(req.password) < 8:
            raise HTTPException(status_code=400, detail="The password needs at least 8 characters")
        if db.query(User).filter(User.username == username).first():
            raise HTTPException(status_code=409, detail="That username is taken")
        if inv.kind == "member":
            home, role = inv.org_id, inv.role
        else:
            name = f"Guest: {username}"
            org = db.query(Organisation).filter(Organisation.name == name).first()
            if org is None:
                org = Organisation(name=name)
                db.add(org)
                db.flush()
            home, role = org.id, "viewer"
        user = User(username=username, password_hash=hash_password(req.password), role=role, org_id=home,
                    created_at=now, failed_login_attempts=0, locked_until=None)
        db.add(user)
        db.flush()

    if inv.kind == "member":
        if user_firm_id(db, user) != inv.org_id:
            m = db.query(Membership).filter(Membership.user_id == user.id, Membership.org_id == inv.org_id).first()
            if m is None:
                db.add(Membership(user_id=user.id, org_id=inv.org_id, role=inv.role))
            else:
                m.role = inv.role
    else:
        if db.get(Project, inv.project_id) is None:
            raise HTTPException(status_code=400, detail="This invitation is not valid or has expired")
        expires = now + timedelta(days=inv.guest_days) if inv.guest_days else None
        role = inv.role if inv.role in GUEST_ROLES else "viewer"
        g = db.query(ProjectGuest).filter(ProjectGuest.project_id == inv.project_id, ProjectGuest.user_id == user.id).first()
        if g is None:
            db.add(ProjectGuest(project_id=inv.project_id, user_id=user.id, role=role, expires_at=expires,
                                invited_by=inv.created_by))
        else:
            g.role, g.expires_at = role, expires
    inv.accepted_at = now
    inv.accepted_user_id = user.id
    db.commit()
    return {"status": "ok", "kind": inv.kind, "org_id": inv.org_id, "project_id": inv.project_id, "username": user.username}
