"""Boards (Project ▾ → 📊 Boards). See app/boards.py.

Everyone on the project can view boards and click charts (price/cost fields hidden from viewers, as in schedules);
editors and admins save boards for the project and save boards as firm templates usable on any project of the firm.
Storage: project storage boards/saved.json; firm templates firms/<firm>/templates/boards.json."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_effective_role, require_authenticated, require_editor_or_admin
from app.boards import board_xlsx, chart, check_elements, elements, values
from app.database import get_db
from app.models import Project
from app.schedules import ScheduleError
from app.storage import _firm_of_project, check_key, get_storage, project_key

router = APIRouter(prefix="/api/projects", tags=["boards"])


class ChartRequest(BaseModel):
    card: Dict[str, Any]
    filters: List[Dict[str, Any]] = []
    values: Optional[List[str]] = None
    which: Optional[str] = None       # rule / missing cards: "fail" (default) or "pass"
    type_value: Optional[str] = None  # rule / missing cards: only this Family and Type


class Board(BaseModel):
    name: str
    cards: List[Dict[str, Any]] = []
    filters: List[Dict[str, Any]] = []
    id: Optional[str] = None


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _check(board: Board) -> Dict[str, Any]:
    name = board.name.strip()
    if not 1 <= len(name) <= 120:
        raise HTTPException(status_code=400, detail="Give the board a name (up to 120 characters)")
    if len(board.cards) > 24 or len(board.filters) > 8:
        raise HTTPException(status_code=400, detail="Up to 24 charts and 8 filters per board")
    return {"name": name, "cards": board.cards, "filters": board.filters}


@router.post("/{project_id}/boards/chart")
def board_chart(project_id: int, req: ChartRequest, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        return chart(db, project_id, req.card, req.filters, get_effective_role(request, db))
    except (ScheduleError, StopIteration) as e:
        raise HTTPException(status_code=400, detail=str(e) or "This chart cannot be built")


@router.post("/{project_id}/boards/elements")
def board_elements(project_id: int, req: ChartRequest, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        if req.card.get("kind") in ("rule", "missing"):
            return {"groups": {"selected": check_elements(db, project_id, req.card, req.filters, get_effective_role(request, db),
                                                          req.which or "fail", req.type_value)}}
        return elements(db, project_id, req.card, req.filters, get_effective_role(request, db), req.values)
    except ScheduleError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/boards/values")
def board_values(project_id: int, category: str, field: str, request: Request, q: str = Query("", max_length=100),
                 db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        return values(db, project_id, category, field, get_effective_role(request, db), q)
    except ScheduleError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _boards_key(db, project_id):
    return project_key(db, project_id, "boards", "saved.json")


def _templates_key(db, project_id):
    return check_key(f"firms/{_firm_of_project(db, project_id)}/templates/boards.json")


def _upsert(key: str, board: Dict[str, Any], user, limit: int, board_id: Optional[str] = None) -> Dict[str, Any]:
    store = get_storage()
    items = store.read_json(key, []) or []
    existing = next((b for b in items if (board_id and b.get("id") == board_id) or b["name"].lower() == board["name"].lower()), None)
    entry = {"id": existing["id"] if existing else uuid.uuid4().hex[:12], **board, "saved_by": getattr(user, "username", "") or "",
             "saved_at": datetime.utcnow().isoformat(timespec="seconds") + "Z"}
    items = [b for b in items if b is not existing] + [entry]
    if len(items) > limit:
        raise HTTPException(status_code=400, detail=f"Up to {limit} saved")
    store.write_json(key, items)
    return entry


def _remove(key: str, item_id: str) -> Dict[str, Any]:
    store = get_storage()
    items = store.read_json(key, []) or []
    keep = [b for b in items if b.get("id") != item_id]
    if len(keep) == len(items):
        raise HTTPException(status_code=404, detail="Not found")
    store.write_json(key, keep)
    return {"deleted": item_id}


@router.get("/{project_id}/boards")
def board_list(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return {"boards": get_storage().read_json(_boards_key(db, project_id), []) or [],
            "templates": get_storage().read_json(_templates_key(db, project_id), []) or []}


@router.post("/{project_id}/boards")
def board_save(project_id: int, board: Board, db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    return _upsert(_boards_key(db, project_id), _check(board), user, 100, board.id)


@router.delete("/{project_id}/boards/{board_id}")
def board_delete(project_id: int, board_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    return _remove(_boards_key(db, project_id), board_id)


@router.post("/{project_id}/boards/templates")
def template_save(project_id: int, board: Board, db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    return _upsert(_templates_key(db, project_id), _check(board), user, 100)


@router.delete("/{project_id}/boards/templates/{template_id}")
def template_delete(project_id: int, template_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    return _remove(_templates_key(db, project_id), template_id)


class ExportRequest(BaseModel):
    name: str = "Board"
    cards: List[Dict[str, Any]] = []
    filters: List[Dict[str, Any]] = []


@router.post("/{project_id}/boards/export.xlsx")
def board_export(project_id: int, req: ExportRequest, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    import re
    from fastapi.responses import Response
    p = _project(db, project_id)
    if not req.cards or len(req.cards) > 24:
        raise HTTPException(status_code=400, detail="Export 1 to 24 charts")
    data = board_xlsx(db, project_id, req.name, req.cards, req.filters, get_effective_role(request, db))
    safe = re.sub(r"[^\w\-.]", "_", f"{p.name}_{req.name}").strip("_") or "board"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"', "Cache-Control": "private, no-store"})
