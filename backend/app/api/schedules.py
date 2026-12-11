"""Revit-style schedules (Project ▾ → 📋 Schedules). See app/schedules.py.

Everyone on the project can build and export schedules (price and cost fields hidden from viewers); editors and
admins save them for the project (kept in project storage: schedules/saved.json)."""
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.account_link import charged
from app.auth import get_effective_role, require_authenticated, require_editor_or_admin
from app.database import get_db
from app.models import Project
from app.schedules import PREVIEW_ROWS, ScheduleError, categories, fields, row_items, run, xlsx
from app.storage import get_storage, project_key

router = APIRouter(prefix="/api/projects", tags=["schedules"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class Spec(BaseModel):
    category: str
    fields: List[str]
    filters: List[Dict[str, Any]] = []
    sort: List[Dict[str, Any]] = []
    itemize: bool = True
    headers: bool = False
    totals: bool = True


class RunRequest(BaseModel):
    spec: Spec
    row: Optional[int] = None
    name: str = "Schedule"


class SaveRequest(BaseModel):
    name: str
    spec: Spec


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _role(request: Request, db: Session) -> Optional[str]:
    return get_effective_role(request, db)


@router.get("/{project_id}/schedules/categories")
def schedule_categories(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return categories(db, project_id)


@router.get("/{project_id}/schedules/fields")
def schedule_fields(project_id: int, category: str, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        return fields(db, project_id, category, _role(request, db))
    except ScheduleError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/schedules/run")
def schedule_run(project_id: int, req: RunRequest, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        if req.row is not None:
            return {"models": row_items(db, project_id, req.spec.model_dump(), _role(request, db), req.row)}
        res = run(db, project_id, req.spec.model_dump(), _role(request, db))
    except ScheduleError as e:
        raise HTTPException(status_code=400, detail=str(e))
    res["truncated"] = len(res["rows"]) > PREVIEW_ROWS
    res["rows"] = res["rows"][:PREVIEW_ROWS]
    return res


@router.post("/{project_id}/schedules/export.xlsx")
def schedule_export(project_id: int, req: RunRequest, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated),
                    _credit=Depends(charged("export schedule"), scope="function")):
    p = _project(db, project_id)
    try:
        data = xlsx(db, project_id, req.spec.model_dump(), _role(request, db), req.name)
    except ScheduleError as e:
        raise HTTPException(status_code=400, detail=str(e))
    safe = re.sub(r"[^\w\-.]", "_", f"{p.name}_{req.name}").strip("_") or "schedule"
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"', "Cache-Control": "private, no-store"})


def _key(db: Session, project_id: int) -> str:
    return project_key(db, project_id, "schedules", "saved.json")


@router.get("/{project_id}/schedules")
def schedule_list(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return get_storage().read_json(_key(db, project_id), []) or []


@router.post("/{project_id}/schedules")
def schedule_save(project_id: int, req: SaveRequest, db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    name = req.name.strip()
    if not 1 <= len(name) <= 120:
        raise HTTPException(status_code=400, detail="Give the schedule a name (up to 120 characters)")
    store, key = get_storage(), _key(db, project_id)
    items = store.read_json(key, []) or []
    existing = next((s for s in items if s["name"].lower() == name.lower()), None)
    entry = {"id": existing["id"] if existing else uuid.uuid4().hex[:12], "name": name, "spec": req.spec.model_dump(),
             "saved_by": getattr(user, "username", "") or "", "saved_at": datetime.utcnow().isoformat(timespec="seconds") + "Z"}
    items = [s for s in items if s is not existing] + [entry]
    if len(items) > 200:
        raise HTTPException(status_code=400, detail="Up to 200 saved schedules per project")
    store.write_json(key, items)
    return entry


@router.delete("/{project_id}/schedules/{schedule_id}")
def schedule_delete(project_id: int, schedule_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    store, key = get_storage(), _key(db, project_id)
    items = store.read_json(key, []) or []
    keep = [s for s in items if s.get("id") != schedule_id]
    if len(keep) == len(items):
        raise HTTPException(status_code=404, detail="Not found")
    store.write_json(key, keep)
    return {"deleted": schedule_id}
