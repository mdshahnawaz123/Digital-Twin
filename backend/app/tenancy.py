"""Platform F2: firms (tenants).

Every project and every user belongs to one firm (`organisations`). With sign-in on, a signed-in user can reach only
objects of their own firm: one guard on the API routers checks every project, model, issue, viewpoint and user id in
the path, and the model ids in the query string. An object of another firm answers **404** (as if it did not exist),
so ids of other firms cannot even be probed. With sign-in off (the single-user in-house install) nothing changes.

Existing installs: on start-up every project and user without a firm is put in the "Default firm".
"""
from typing import Optional

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Issue, Membership, ModelFile, Organisation, Project, ProjectGuest, User, UserSession, Viewpoint

DEFAULT_FIRM = "Default firm"

# query-string parameters that name a model (compare, checks)
_MODEL_QUERY_PARAMS = ("model_id", "base_model_id", "target_model_id")


def ensure_default_firm(db: Session) -> Organisation:
    """Create the default firm if needed and put every project and user without a firm in it (idempotent)."""
    org = db.query(Organisation).filter(Organisation.name == DEFAULT_FIRM).first()
    if org is None:
        org = Organisation(name=DEFAULT_FIRM)
        db.add(org)
        db.commit()
        db.refresh(org)
    # write only when something needs it, so a normal start-up sends no write at all (read-only runs stay read-only)
    changed = 0
    for model in (Project, User):
        q = db.query(model).filter(model.org_id.is_(None))
        if q.first() is not None:
            changed += q.update({"org_id": org.id}, synchronize_session=False)
    if changed:
        db.commit()
    return org


def default_firm_id(db: Session) -> int:
    return ensure_default_firm(db).id


GUEST_ROLES = ("viewer", "editor")  # a guest is never an admin
_RANK = {"viewer": 1, "editor": 2, "admin": 3}


def _signed_in(request: Request, db: Session):
    """(session, user) of the signed-in caller, or (None, None): sign-in off, or no valid session (the route's own role
    check then answers 401)."""
    from datetime import datetime

    from app.auth import is_auth_enabled

    if not is_auth_enabled():
        return None, None
    sid = request.cookies.get("session_id")
    if not sid:
        return None, None
    sess = db.query(UserSession).filter(UserSession.id == sid).first()
    if not sess or sess.expires_at < datetime.utcnow():
        return None, None
    user = db.get(User, sess.user_id)
    return (sess, user) if user else (None, None)


def _signed_in_user(request: Request, db: Session) -> Optional[User]:
    return _signed_in(request, db)[1]


def user_firm_id(db: Session, user: User) -> int:
    """The user's HOME firm."""
    return user.org_id if user.org_id is not None else default_firm_id(db)


def role_in_firm(db: Session, user: User, org_id: int) -> Optional[str]:
    """The user's role in a firm: their account role in the home firm, the membership role elsewhere, else None."""
    if org_id == user_firm_id(db, user):
        return user.role
    m = db.query(Membership).filter(Membership.user_id == user.id, Membership.org_id == org_id).first()
    return m.role if m else None


def active_firm_id(db: Session, user: User, sess: Optional[UserSession]) -> int:
    """The firm this session works in: the chosen one if the user still belongs to it, else the home firm."""
    if sess is not None and sess.active_org_id is not None and role_in_firm(db, user, sess.active_org_id):
        return sess.active_org_id
    return user_firm_id(db, user)


def guest_role(db: Session, user: User, project_id: int) -> Optional[str]:
    """The user's guest role on a project, if invited and not expired."""
    from datetime import datetime

    g = db.query(ProjectGuest).filter(ProjectGuest.project_id == project_id, ProjectGuest.user_id == user.id).first()
    if g is None or (g.expires_at is not None and g.expires_at < datetime.utcnow()):
        return None
    return g.role if g.role in GUEST_ROLES else "viewer"


def guest_project_ids(db: Session, user: User):
    from datetime import datetime

    now = datetime.utcnow()
    return [g.project_id for g in db.query(ProjectGuest).filter(ProjectGuest.user_id == user.id).all()
            if g.expires_at is None or g.expires_at >= now]


def _project_firm(db: Session, project_id: int) -> Optional[int]:
    p = db.get(Project, project_id)
    if p is None:
        return None
    return p.org_id if p.org_id is not None else default_firm_id(db)


def _owner_project(db: Session, kind: str, oid: int) -> Optional[int]:
    if kind == "project":
        return oid if db.get(Project, oid) is not None else None
    obj = {"model": ModelFile, "issue": Issue, "viewpoint": Viewpoint}[kind]
    o = db.get(obj, oid)
    return None if o is None else o.project_id


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Not found")


def _as_int(v) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def access_role(db: Session, user: User, firm: int, kind: str, raw_id) -> Optional[str]:
    """The caller's role for one object, or raise 404 if it belongs to another firm (and is not shared with them as a
    guest). Unknown objects return None (the route answers 404 itself)."""
    oid = _as_int(raw_id)
    if oid is None:
        return None
    if kind == "user":
        u = db.get(User, oid)
        if u is None:
            return None
        if user_firm_id(db, u) == firm or db.query(Membership).filter(Membership.user_id == oid, Membership.org_id == firm).first():
            return role_in_firm(db, user, firm)
        raise _not_found()
    pid = _owner_project(db, kind, oid)
    if pid is None:
        return None
    if _project_firm(db, pid) == firm:
        return role_in_firm(db, user, firm)
    g = guest_role(db, user, pid)
    if g is not None:
        return g
    raise _not_found()


def check_firm(db: Session, firm: int, kind: str, raw_id) -> None:
    """Back-compatible check used by older callers (no guests): 404 if the object belongs to another firm."""
    oid = _as_int(raw_id)
    if oid is None:
        return
    if kind == "user":
        u = db.get(User, oid)
        if u is not None and user_firm_id(db, u) != firm:
            raise _not_found()
        return
    pid = _owner_project(db, kind, oid)
    if pid is not None and _project_firm(db, pid) != firm:
        raise _not_found()


def firm_guard(request: Request, db: Session = Depends(get_db)) -> None:
    """Router-level dependency: every id in the path / query must belong to the caller's active firm, or be a project the
    caller is a guest of. Stores the caller's effective role for this request (`request.state.effective_role`), which
    the role checks use instead of the account role."""
    sess, user = _signed_in(request, db)
    if user is None:
        return
    if (user.username or "").startswith("share:") and request.method not in ("GET", "HEAD", "OPTIONS"):
        # buyer / investor share link: look only (no changes, no AI questions)
        raise HTTPException(status_code=403, detail="This is a view-only link")
    firm = active_firm_id(db, user, sess)
    effective = role_in_firm(db, user, firm)
    roles = []  # role for each object named in the request; the LOWEST wins
    pp = request.path_params
    for name, kind in (("project_id", "project"), ("model_id", "model"), ("issue_id", "issue"),
                       ("viewpoint_id", "viewpoint"), ("user_id", "user")):
        if name in pp:
            r = access_role(db, user, firm, kind, pp[name])
            if r is not None:
                roles.append(r)
    for name in _MODEL_QUERY_PARAMS:
        if name in request.query_params:
            r = access_role(db, user, firm, "model", request.query_params.get(name))
            if r is not None:
                roles.append(r)
    if roles:
        effective = min(roles, key=lambda r: _RANK.get(r, 0))
    request.state.effective_role = effective


def assert_in_caller_firm(request: Request, db: Session, kind: str, raw_id) -> None:
    """For ids sent in a form body (upload, live import), which the router guard cannot see. Guests are refused there:
    uploads and imports belong to the firm's own staff."""
    sess, user = _signed_in(request, db)
    if user is not None:
        check_firm(db, active_firm_id(db, user, sess), kind, raw_id)


def caller_firm_id(request: Request, db: Session) -> Optional[int]:
    """The caller's ACTIVE firm id, or None when sign-in is off (everything visible, as before)."""
    sess, user = _signed_in(request, db)
    return None if user is None else active_firm_id(db, user, sess)


def caller_guest_project_ids(request: Request, db: Session):
    sess, user = _signed_in(request, db)
    return [] if user is None else guest_project_ids(db, user)


def token_firm_id(db: Session, token) -> Optional[int]:
    """The firm an API key belongs to: its project's firm, else the firm of the admin who made it."""
    if token.project_id is not None:
        return _project_firm(db, token.project_id)
    u = db.query(User).filter(User.username == token.created_by).first() if token.created_by else None
    return user_firm_id(db, u) if u is not None else default_firm_id(db)


def token_may_see_project(db: Session, token, project_id: int) -> bool:
    """A key tied to a project sees only that project; a key not tied to one sees only its own firm's projects."""
    if token.project_id is not None:
        return token.project_id == project_id
    return _project_firm(db, project_id) == token_firm_id(db, token)

