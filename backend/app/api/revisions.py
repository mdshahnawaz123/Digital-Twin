"""V2: revision change report API. Read: any signed-in role (statuses only, never prices). Baseline: editor/admin."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import require_authenticated, require_editor_or_admin
from app.database import get_db
from app.models import Project
from app.revision_report import RevisionError, excel, list_snapshots, pdf, report, take_snapshot

router = APIRouter(prefix="/api/projects", tags=["revisions"])


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _report(db: Session, project_id: int, before: Optional[str], after: Optional[str]):
    try:
        return report(db, project_id, before, after)
    except RevisionError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _fname(p: Project, ext: str) -> str:
    return re.sub(r"[^\w\-.]", "_", p.name).strip("_") + f"_revision_report.{ext}"


@router.get("/{project_id}/revisions/snapshots")
def snapshots(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return {"snapshots": list_snapshots(project_id)}


@router.post("/{project_id}/revisions/baseline")
def set_baseline(project_id: int, db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    st = take_snapshot(db, project_id, f"baseline set by {getattr(user, 'username', None) or 'local'}", kind="baseline")
    return {"id": st["id"], "taken_at": st["taken_at"], "units": len(st["units"]), "models": len(st["models"]),
            "fix_pack_open": len(st["fix_pack"]["ids"])}


@router.get("/{project_id}/revisions/report")
def revision_report(project_id: int, before: Optional[str] = Query(None), after: Optional[str] = Query(None),
                    db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return _report(db, project_id, before, after)


@router.get("/{project_id}/revisions/report.xlsx")
def revision_report_xlsx(project_id: int, before: Optional[str] = Query(None), after: Optional[str] = Query(None),
                         db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = _project(db, project_id)
    data = excel(p.name, _report(db, project_id, before, after))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{_fname(p, "xlsx")}"'})


@router.get("/{project_id}/revisions/report.pdf")
def revision_report_pdf(project_id: int, before: Optional[str] = Query(None), after: Optional[str] = Query(None),
                        db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = _project(db, project_id)
    data = pdf(p.name, _report(db, project_id, before, after))
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{_fname(p, "pdf")}"'})
