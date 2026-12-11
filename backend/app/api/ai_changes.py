"""AI change log and undo routes.

Lets AI clients make direct edits via an edit key (scope="project:edit") and tracks
those changes in ai_change_log for full auditability and reversible undo.
"""
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.auth import get_current_session, get_effective_role, is_auth_enabled, verify_csrf
from app.database import get_db
from app.models import AIChangeLog, ApiToken, Issue, IssueComment, ModelFile, Project, User
from app.tenancy import assert_in_caller_firm

router = APIRouter(tags=["ai changes"])


class EditCaller:
    def __init__(self, via: str, username: str, token_id: Optional[int], project_id: int):
        self.via = via  # "token" | "session" | "open"
        self.username = username
        self.token_id = token_id
        self.project_id = project_id


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_edit_caller(request: Request, db: Session, target_project_id: int) -> EditCaller:
    """Verifies that the caller has edit access to target_project_id, via either:
    1. An edit key (Bearer token) with scope 'project:edit' bound to target_project_id.
    2. An active editor or admin session inside the project's firm, with valid CSRF.
    """
    proj = db.get(Project, target_project_id)
    if not proj:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")

    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        raw = auth[7:].strip()
        row = db.query(ApiToken).filter(ApiToken.token_hash == _hash(raw)).first() if raw else None
        if row is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key is not known here.")
        if row.revoked_at is not None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key has been revoked.")
        if row.expires_at is not None and row.expires_at < datetime.utcnow():
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key has expired.")
        if row.scope != "project:edit":
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This key is for '{row.scope}', not 'project:edit'.")
        if row.project_id != target_project_id:
            # Per T-015: "same key on another project -> 404"
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such project, or this key is for another project.")
        if proj.is_confidential:
            # Per T-015: "on a confidential project -> refused"
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot edit confidential project.")

        row.last_used_at = datetime.utcnow()
        row.use_count = (row.use_count or 0) + 1
        db.commit()

        username = f"api-key:{row.label}"
        request.state.audit_username = username
        return EditCaller(via="token", username=username, token_id=row.id, project_id=target_project_id)

    # Session authentication
    if not is_auth_enabled():
        request.state.audit_username = "admin"
        return EditCaller(via="open", username="admin", token_id=None, project_id=target_project_id)

    sess = get_current_session(request, db)
    if sess is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Sign in, or send an edit key as 'Authorization: Bearer <token>'."
        )

    # Verify CSRF for session
    verify_csrf(request, sess)

    user = db.get(User, sess.user_id)
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")

    role = getattr(request.state, "effective_role", None) or get_effective_role(request, db) or user.role
    if role not in ("editor", "admin"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Forbidden: role '{role}' lacks permission for this action (required: editor, admin)"
        )

    username = user.username or "editor"
    request.state.audit_username = username
    return EditCaller(via="session", username=username, token_id=None, project_id=target_project_id)


def get_view_caller(request: Request, db: Session, target_project_id: int):
    proj = db.get(Project, target_project_id)
    if not proj:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")

    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        raw = auth[7:].strip()
        row = db.query(ApiToken).filter(ApiToken.token_hash == _hash(raw)).first() if raw else None
        if row is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key is not known here.")
        if row.revoked_at is not None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key has been revoked.")
        if row.expires_at is not None and row.expires_at < datetime.utcnow():
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This key has expired.")
        if row.scope not in ("models:read", "project:edit"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This key is for '{row.scope}'.")
        from app.tenancy import token_may_see_project
        if not token_may_see_project(db, row, target_project_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such project, or this key is for another project.")
        if proj.is_confidential and row.project_id is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot read confidential project.")
        return row

    if not is_auth_enabled():
        return None

    sess = get_current_session(request, db)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in or send Bearer token.")

    user = db.get(User, sess.user_id)
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")

    assert_in_caller_firm(request, db, "project", target_project_id)
    return user


@router.get("/api/projects/{project_id}/ai-changes")
def list_ai_changes(
    project_id: int,
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    get_view_caller(request, db, project_id)
    changes = (
        db.query(AIChangeLog)
        .filter(AIChangeLog.project_id == project_id)
        .order_by(AIChangeLog.id.desc())
        .limit(limit)
        .all()
    )
    out = []
    for c in changes:
        try:
            b = json.loads(c.before_json)
        except Exception:
            b = {}
        try:
            a = json.loads(c.after_json)
        except Exception:
            a = {}
        out.append({
            "id": c.id,
            "project_id": c.project_id,
            "token_id": c.token_id,
            "at": c.at.isoformat() if c.at else None,
            "kind": c.kind,
            "object_id": c.object_id,
            "before": b,
            "after": a,
            "undone_at": c.undone_at.isoformat() if c.undone_at else None,
        })
    return out


def check_undo_access(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    return get_edit_caller(request, db, project_id)


@router.post("/api/projects/{project_id}/ai-changes/{change_id}/undo")
def undo_ai_change(
    project_id: int,
    change_id: int,
    request: Request,
    db: Session = Depends(get_db),
    caller: EditCaller = Depends(check_undo_access),
) -> Dict[str, Any]:
    change = db.query(AIChangeLog).filter(
        AIChangeLog.id == change_id,
        AIChangeLog.project_id == project_id,
    ).first()
    if not change:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change not found")
    if change.undone_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change has already been undone")

    if change.kind == "model_placement":
        try:
            mid = int(change.object_id)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid model object_id")
        m = db.get(ModelFile, mid)
        if not m or m.project_id != project_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Model not found")

        try:
            before = json.loads(change.before_json)
            after = json.loads(change.after_json)
        except Exception:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Invalid change log JSON")

        def _close(a, b, eps=1e-4):
            if a is None or b is None:
                return a == b
            return abs(float(a) - float(b)) < eps

        if not (
            _close(m.place_x, after.get("place_x"))
            and _close(m.place_y, after.get("place_y"))
            and _close(m.place_z, after.get("place_z"))
            and _close(m.place_rot_deg, after.get("place_rot_deg"))
        ):
            raise HTTPException(status.HTTP_409_CONFLICT, "Placement has changed since this edit.")

        m.place_x = float(before.get("place_x", 0.0))
        m.place_y = float(before.get("place_y", 0.0))
        m.place_z = float(before.get("place_z", 0.0))
        m.place_rot_deg = float(before.get("place_rot_deg", 0.0))
        m.georef_source = str(before.get("georef_source", "manual"))

        change.undone_at = datetime.utcnow()
        db.commit()
        return {"ok": True, "change_id": change.id, "undone_at": change.undone_at.isoformat()}

    elif change.kind == "issue_created":
        try:
            iid = int(change.object_id)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid issue object_id")
        issue = db.get(Issue, iid)
        if not issue or issue.project_id != project_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Issue not found")

        # Per T-015: "Issue creation is undone by closing the issue with a note, never by deleting it."
        issue.status = "closed"
        note = f"Closed via undo of AI change #{change.id}"
        if issue.description:
            issue.description = issue.description + f"\n\n[{note}]"
        else:
            issue.description = note

        comment = IssueComment(
            guid=str(uuid.uuid4()),
            issue_id=issue.id,
            author=caller.username,
            comment=note,
            date=datetime.utcnow(),
        )
        db.add(comment)
        change.undone_at = datetime.utcnow()
        db.commit()
        return {"ok": True, "change_id": change.id, "undone_at": change.undone_at.isoformat()}

    raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown change kind: {change.kind}")
