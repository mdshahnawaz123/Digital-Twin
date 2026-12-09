"""ISO 19650 information status of a project's models and handover documents (app/info_status.py)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, get_effective_role, require_authenticated, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.info_status import STATES, StatusError, apply_status, code_list, describe
from app.models import HandoverDocument, InfoStatusHistory, ModelFile, Project

router = APIRouter(prefix="/api/projects", tags=["info-status"])


class StatusIn(BaseModel):
    code: Optional[str] = Field(default=None, max_length=10)  # empty = clear
    revision: Optional[str] = Field(default=None, max_length=20)
    note: str = Field(default="", max_length=1000)


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _row(kind: str, obj, name: str) -> dict:
    return {"kind": kind, "id": obj.id, "name": name, **describe(obj)}


@router.get("/{project_id}/info-status")
def project_status(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """The code list and the current status of every latest model and every handover document, counted by CDE state."""
    _project(db, project_id)
    models = (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
              .order_by(ModelFile.id).all())
    docs = db.query(HandoverDocument).filter(HandoverDocument.project_id == project_id).order_by(HandoverDocument.id).all()
    items = [_row("model", m, m.filename) for m in models] + [_row("document", d, d.title) for d in docs]
    counts = {k: 0 for k in STATES}
    counts["not_set"] = 0
    for it in items:
        counts[it["cde_state"] or "not_set"] = counts.get(it["cde_state"] or "not_set", 0) + 1
    return {**code_list(), "items": items, "counts": counts}


def _set(db: Session, request: Request, project_id: int, kind: str, obj, req: StatusIn, user) -> dict:
    try:
        h = apply_status(db, project_id=project_id, kind=kind, obj=obj, code=req.code, revision=req.revision,
                         note=req.note, username=getattr(user, "username", "") or "", role=get_effective_role(request, db))
    except StatusError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    db.commit()
    return {**_row(kind, obj, getattr(obj, "filename", None) or getattr(obj, "title", "")), "changed": h is not None}


@router.patch("/{project_id}/info-status/models/{model_id}", dependencies=[Depends(verify_csrf)])
def set_model_status(project_id: int, model_id: int, req: StatusIn, request: Request, db: Session = Depends(get_db),
                     _e=Depends(require_editor_or_admin), user=Depends(get_current_user)):
    m = db.get(ModelFile, model_id)
    if m is None or m.project_id != project_id:
        raise HTTPException(status_code=404, detail="Model not found in this project")
    return _set(db, request, project_id, "model", m, req, user)


@router.patch("/{project_id}/info-status/documents/{document_id}", dependencies=[Depends(verify_csrf)])
def set_document_status(project_id: int, document_id: int, req: StatusIn, request: Request, db: Session = Depends(get_db),
                        _e=Depends(require_editor_or_admin), user=Depends(get_current_user)):
    d = db.get(HandoverDocument, document_id)
    if d is None or d.project_id != project_id:
        raise HTTPException(status_code=404, detail="Document not found in this project")
    return _set(db, request, project_id, "document", d, req, user)


@router.get("/{project_id}/info-status/history")
def status_history(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated),
                   kind: Optional[str] = None, object_id: Optional[int] = None, limit: int = 200):
    _project(db, project_id)
    q = db.query(InfoStatusHistory).filter(InfoStatusHistory.project_id == project_id)
    if kind in ("model", "document"):
        q = q.filter(InfoStatusHistory.kind == kind)
    if object_id is not None:
        q = q.filter(InfoStatusHistory.object_id == object_id)
    rows = q.order_by(InfoStatusHistory.id.desc()).limit(max(1, min(limit, 1000))).all()
    return [{"id": h.id, "kind": h.kind, "object_id": h.object_id, "from_code": h.from_code, "to_code": h.to_code,
             "from_revision": h.from_revision, "to_revision": h.to_revision, "changed_by": h.changed_by,
             "note": h.note, "changed_at": h.changed_at} for h in rows]
