"""Model bridge: lets another application on this machine read the concept outline of a processed IFC model.

REA Spacio (the early-design tool) has no IFC engine of its own, and should not have one: the model is already
here, read, checked and versioned. These routes hand it the small part it needs - storeys, plan footprints,
spaces and units - and nothing else. They are read-only.

Two ways in:
  * a read-only key (`Authorization: Bearer <token>`), made by an admin and shown once, for the other app;
  * an ordinary signed-in session, so this interface can use the same routes.

A key tied to one project can read only that project. A key that is not tied to a project cannot read a
project marked confidential: that has to be deliberate, with a key made for it.
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_session, is_auth_enabled, require_admin, verify_csrf
from app.concept_outline import CONTRACT, DEFAULT_SIMPLIFY, MAX_SPACES, OutlineError, concept_outline
from app.database import get_db
from app.models import ApiToken, ConceptVersion, Issue, ModelFile, Project, User, UserSession

router = APIRouter(tags=["model bridge"])            # key management: admin only, behind the usual guards
bridge_router = APIRouter(tags=["model bridge"])     # reading: its own key or session check

SCOPE = "models:read"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Identity:
    """Who is asking, and what they may see."""

    def __init__(self, via: str, label: str, project_id: Optional[int]):
        self.via = via                  # token | session | open
        self.label = label
        self.project_id = project_id    # None = every project this instance holds
        self.allowed: Optional[set] = None  # signed-in caller: the projects of their active firm + guest projects


def bridge_identity(request: Request, db: Session = Depends(get_db),
                    sess: Optional[UserSession] = Depends(get_current_session)) -> Identity:
    header = request.headers.get("Authorization") or ""
    if header[:7].lower() == "bearer ":
        raw = header[7:].strip()
        row = db.query(ApiToken).filter(ApiToken.token_hash == _hash(raw)).first() if raw else None
        if row is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key is not known here.")
        if row.revoked_at is not None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key has been revoked.")
        if row.expires_at is not None and row.expires_at < datetime.utcnow():
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key has expired.")
        if row.scope != SCOPE:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This key is for '{row.scope}', not '{SCOPE}'.")
        row.last_used_at = datetime.utcnow()
        row.use_count = (row.use_count or 0) + 1
        db.commit()
        ident = Identity("token", row.label or "key", row.project_id)
        ident.token = row
        return ident
    if not is_auth_enabled():
        return Identity("open", "sign-in is switched off", None)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Sign in, or send a read-only key as 'Authorization: Bearer <token>'.")
    user = db.query(User).filter(User.id == sess.user_id).first()
    ident = Identity("session", user.username if user else "signed in", None)
    # the list routes take no id in the path, so the firm guard cannot scope them: keep a signed-in caller inside
    # their active firm and the projects they are a guest of (review 2026-12-11)
    from app.tenancy import active_firm_id, guest_project_ids
    if user is not None:
        firm = active_firm_id(db, user, sess)
        ident.allowed = {pid for (pid,) in db.query(Project.id).filter(Project.org_id == firm)} | set(guest_project_ids(db, user))
    else:
        ident.allowed = set()
    return ident


def _project_visible(db: Session, who: Identity, project_id: int) -> bool:
    if who.allowed is not None and project_id not in who.allowed:
        return False
    if who.project_id is not None:
        return project_id == who.project_id
    if who.via == "token":
        p = db.query(Project).filter(Project.id == project_id).first()
        if p and p.is_confidential:
            return False
        # a key not tied to a project reads only its own firm's projects (review 2026-12-08)
        from app.tenancy import token_may_see_project
        tok = getattr(who, "token", None)
        return tok is None or token_may_see_project(db, tok, project_id)
    return True


def _visible(db: Session, who: Identity, m: ModelFile) -> bool:
    return _project_visible(db, who, m.project_id)


# ----------------------------------------------------------------------------- reading (key or session)
@bridge_router.get("/api/bridge/ping")
def ping(who: Identity = Depends(bridge_identity)) -> Dict[str, Any]:
    """Who am I talking to, and does it speak my contract."""
    return {"ok": True, "app": "Masterplan Twin", "contract": CONTRACT, "scope": SCOPE,
            "via": who.via, "label": who.label, "project_id": who.project_id}


@bridge_router.get("/api/bridge/models")
def list_models(db: Session = Depends(get_db), who: Identity = Depends(bridge_identity),
                project_id: Optional[int] = Query(None), latest_only: bool = Query(True)) -> List[Dict[str, Any]]:
    """Models this key may read. Only models that finished importing can give an outline."""
    q = db.query(ModelFile)
    if who.allowed is not None:
        q = q.filter(ModelFile.project_id.in_(who.allowed))
    if who.project_id is not None:
        q = q.filter(ModelFile.project_id == who.project_id)
    if project_id is not None:
        q = q.filter(ModelFile.project_id == project_id)
    if latest_only:
        q = q.filter(ModelFile.is_latest.is_(True))
    names = {p.id: (p.name, p.is_confidential) for p in db.query(Project).all()}
    out = []
    for m in q.order_by(ModelFile.project_id, ModelFile.name).all():
        if not _visible(db, who, m):
            continue
        name, conf = names.get(m.project_id, ("", False))
        out.append({"id": m.id, "name": m.name, "filename": m.filename, "status": m.status,
                    "project_id": m.project_id, "project_name": name, "project_confidential": bool(conf),
                    "version": m.version, "is_latest": bool(m.is_latest), "element_count": m.element_count,
                    "sha256": m.sha256, "has_outline": m.status == "ready"})
    return out


@bridge_router.get("/api/bridge/models/{model_id}/concept-outline")
def model_concept_outline(model_id: int, db: Session = Depends(get_db), who: Identity = Depends(bridge_identity),
                          spaces: bool = Query(True), units: bool = Query(True),
                          simplify: float = Query(DEFAULT_SIMPLIFY, ge=0.0, le=5.0),
                          max_spaces: int = Query(MAX_SPACES, ge=0, le=20000)) -> Dict[str, Any]:
    """Storeys, footprints, rooms and homes of one model, in local metres about a stated origin."""
    m = db.query(ModelFile).filter(ModelFile.id == model_id).first()
    if m is None or not _visible(db, who, m):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such model here, or this key may not read it.")
    try:
        return concept_outline(db, m, spaces=spaces, units=units, simplify=simplify, max_spaces=max_spaces)
    except OutlineError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e


@bridge_router.get("/api/bridge/markups")
def list_bridge_markups(
    db: Session = Depends(get_db),
    who: Identity = Depends(bridge_identity),
    project_id: Optional[int] = Query(None),
    concept_version_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=200),
) -> List[Dict[str, Any]]:
    """Read-only list of design review markups (issues with vector markup) so REA Spacio can show redlines alongside options."""
    q = db.query(Issue).filter(Issue.markup_json.is_not(None))
    if who.allowed is not None:
        q = q.filter(Issue.project_id.in_(who.allowed))
    if who.project_id is not None:
        q = q.filter(Issue.project_id == who.project_id)
    if project_id is not None:
        q = q.filter(Issue.project_id == project_id)
    if concept_version_id is not None:
        q = q.filter(Issue.concept_version_id == concept_version_id)

    proj_names = {p.id: p.name for p in db.query(Project).all()}
    concept_names = {
        cv.id: f"v{cv.version_no} {cv.option_name}"
        for cv in db.query(ConceptVersion).all()
    }

    out: List[Dict[str, Any]] = []
    for iss in q.order_by(Issue.creation_date.desc()).limit(limit * 2).all():
        if not _project_visible(db, who, iss.project_id):
            continue
        shape_count = 0
        is_sheet = False
        try:
            doc = json.loads(iss.markup_json or "{}")
            if isinstance(doc, dict):
                shape_count = len(doc.get("shapes") or [])
                is_sheet = bool(doc.get("sheet"))
        except Exception:
            pass
        out.append({
            "id": iss.id,
            "project_id": iss.project_id,
            "project_name": proj_names.get(iss.project_id, ""),
            "title": iss.title,
            "description": iss.description or "",
            "status": iss.status,
            "priority": iss.priority,
            "creation_author": iss.creation_author,
            "creation_date": iss.creation_date.isoformat() if iss.creation_date else None,
            "concept_version_id": iss.concept_version_id,
            "concept_option_name": concept_names.get(iss.concept_version_id, "") if iss.concept_version_id else "",
            "snapshot_png_base64": iss.snapshot_png_base64,
            "markup_shape_count": shape_count,
            "is_sheet_markup": is_sheet,
            "comments_count": len(iss.comments or []),
        })
        if len(out) >= limit:
            break
    return out


# ----------------------------------------------------------------------------- keys (admin only)
class TokenNew(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    scope: str = Field(default="models:read")
    project_id: Optional[int] = None
    days: Optional[int] = Field(default=None, ge=1, le=3650)


def _token_row(t: ApiToken) -> Dict[str, Any]:
    return {"id": t.id, "label": t.label, "scope": t.scope, "project_id": t.project_id,
            "created_by": t.created_by, "created_at": t.created_at.isoformat() if t.created_at else None,
            "expires_at": t.expires_at.isoformat() if t.expires_at else None,
            "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
            "use_count": t.use_count, "revoked": t.revoked_at is not None}


@router.post("/api/api-tokens", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_token(req: TokenNew, request: Request, db: Session = Depends(get_db),
                 user: Optional[User] = Depends(require_admin)) -> Dict[str, Any]:
    """Make an API key (models:read or project:edit). Shown once here; only hash is kept."""
    if req.scope not in ("models:read", "project:edit"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown scope '{req.scope}'. Must be 'models:read' or 'project:edit'.")

    if req.scope == "project:edit":
        if req.project_id is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "An edit key must be tied to a project (project_id required).")
        if req.days is None or req.days < 1 or req.days > 90:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "An edit key must have an expiry of at most 90 days (days required, 1-90).")

    if req.project_id is not None:
        p = db.query(Project).filter(Project.id == req.project_id).first()
        if p is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such project.")
        if req.scope == "project:edit" and p.is_confidential:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot create an edit key for a confidential project.")
        # the project id is in the body, which the firm guard does not see: an admin keys only their own firm's projects
        from app.tenancy import assert_in_caller_firm
        assert_in_caller_firm(request, db, "project", req.project_id)

    raw = secrets.token_urlsafe(32)
    row = ApiToken(token_hash=_hash(raw), label=req.label.strip(), scope=req.scope, project_id=req.project_id,
                   created_by=(user.username if user else ""),
                   expires_at=(datetime.utcnow() + timedelta(days=req.days)) if req.days else None)
    db.add(row)
    db.commit()
    db.refresh(row)
    out = _token_row(row)
    out["token"] = raw            # shown once
    out["note"] = "Copy this key now: it is stored only as a hash and cannot be shown again."
    return out


def _mine(request: Request, db: Session, t: ApiToken) -> bool:
    """Admins see and revoke only their own firm's keys (sign-in off: every key)."""
    from app.tenancy import caller_firm_id, token_firm_id
    firm = caller_firm_id(request, db)
    return firm is None or token_firm_id(db, t) == firm


@router.get("/api/api-tokens")
def list_tokens(request: Request, db: Session = Depends(get_db), _u: Optional[User] = Depends(require_admin)) -> List[Dict[str, Any]]:
    return [_token_row(t) for t in db.query(ApiToken).order_by(ApiToken.id.desc()).all() if _mine(request, db, t)]


@router.delete("/api/api-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: int, request: Request, db: Session = Depends(get_db),
                 _u: Optional[User] = Depends(require_admin)) -> Response:
    row = db.query(ApiToken).filter(ApiToken.id == token_id).first()
    if row is None or not _mine(request, db, row):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such key.")
    if row.revoked_at is None:
        row.revoked_at = datetime.utcnow()
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
