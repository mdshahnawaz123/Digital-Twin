"""C2: 4D construction progress API. Import is editor/admin; viewing is any signed-in role."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import require_authenticated, require_editor_or_admin
from app.database import get_db
from app.models import ProgrammeActivity, Project
from app.programme import (
    ProgrammeError, import_programme, load_programme, programme_links, s_curve, status_at, template_xlsx,
)
from app.uploads import read_limited

router = APIRouter(prefix="/api/projects", tags=["programme"])


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _iso(v: Optional[str], name: str) -> Optional[date]:
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} must be a date like 2027-03-15")


@router.get("/{project_id}/programme/template")
def programme_template(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    import re

    p = _project(db, project_id)
    name = re.sub(r"[^\w\-.]", "_", p.name).strip("_") + "_programme_template.xlsx"
    return Response(template_xlsx(db, project_id), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/{project_id}/programme/import")
async def programme_import(project_id: int, file: UploadFile = File(...), mode: str = Query("preview"),
                           data_date: Optional[str] = Query(None, description="Programme status date (P6 data date)"),
                           with_links: bool = Query(False, description="preview only: return activities + element links"),
                           db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        return import_programme(db, project_id, await read_limited(file), file.filename or "programme.csv", mode.lower(),
                                _iso(data_date, "data_date"), getattr(user, "username", None) or "local",
                                with_links=with_links and mode.lower() == "preview")
    except ProgrammeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/programme")
def programme_get(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    acts, imp = load_programme(db, project_id)
    if not imp:
        return {"imported": False, "activities": []}
    for a in acts:
        for k in ("planned_start", "planned_finish", "actual_start", "actual_finish"):
            a[k] = a[k].isoformat() if a[k] else None
        a.pop("global_ids", None)
    return {"imported": True, "filename": imp.filename, "imported_at": imp.imported_at.isoformat() + "Z",
            "imported_by": imp.user_name, "data_date": imp.data_date.isoformat(), "activities": acts}


@router.get("/{project_id}/programme/links")
def programme_links_get(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    r = programme_links(db, project_id)
    return {"links": r["links"], "overlaps": r["overlaps"], "unlinked_activities": r["unlinked_activities"]}


@router.get("/{project_id}/programme/status")
def programme_status(project_id: int, on: str = Query(..., alias="date"), mode: str = Query("actual"),
                     db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        return status_at(db, project_id, _iso(on, "date"), mode)
    except ProgrammeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/programme/scurve")
def programme_scurve(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        return s_curve(db, project_id)
    except ProgrammeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/phasing/timeline")
def programme_phasing_timeline(
    project_id: int,
    db: Session = Depends(get_db),
    _u=Depends(require_authenticated),
):
    """Not provided: construction phasing comes from the imported programme (4D Progress). (Reviewed 2026-11-17:
    the earlier version returned a fixed timeline, dates, progress and cash drawdown unrelated to the project.)"""
    _project(db, project_id)
    return {
        "project_id": project_id,
        "available": False,
        "reason": "Phasing is not invented here. Import the construction programme and use 4D Progress, which "
                  "links real activities and dates to the model.",
        "phases": [],
    }


@router.delete("/{project_id}/programme")
def programme_delete(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    n = db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == project_id).delete()
    from app.models import ProgrammeImport

    db.query(ProgrammeImport).filter(ProgrammeImport.project_id == project_id).delete()
    db.commit()
    from app.programme import _LINK_CACHE

    _LINK_CACHE.clear()
    return {"deleted_activities": n}
