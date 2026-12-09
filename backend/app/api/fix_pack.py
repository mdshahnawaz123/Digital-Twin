"""R1: Revit fix pack API (read: any signed-in role; snapshot: editor/admin). No commercial data in it."""
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import require_authenticated, require_editor_or_admin
from app.database import get_db
from app.fix_pack import CATEGORIES, bcf_zip, compare, current_issues, excel, load_history, summarise, take_snapshot
from app.models import Project

router = APIRouter(prefix="/api/projects", tags=["fix-pack"])


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _name(p: Project, suffix: str) -> str:
    return re.sub(r"[^\w\-.]", "_", p.name).strip("_") + suffix


@router.get("/{project_id}/fix-pack")
def fix_pack(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    issues = current_issues(db, project_id)
    hist = load_history(project_id)
    return {"summary": summarise(issues), "compare": compare(issues, hist),
            "categories": {k: {x: v[x] for x in ("label", "severity", "owner")} for k, v in CATEGORIES.items()},
            "history": [{"taken_at": h["taken_at"], "reason": h["reason"], "total": h["summary"]["total"],
                         "by_category": h["summary"]["by_category"]} for h in hist[-20:]],
            "issues": issues}


@router.get("/{project_id}/fix-pack/bcf")
def fix_pack_bcf(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = _project(db, project_id)
    return Response(bcf_zip(db, project_id, current_issues(db, project_id)), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{_name(p, "_fix_pack.bcfzip")}"'})


@router.get("/{project_id}/fix-pack/excel")
def fix_pack_excel(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = _project(db, project_id)
    issues = current_issues(db, project_id)
    data = excel(db, project_id, issues, compare(issues, load_history(project_id)))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{_name(p, "_fix_pack.xlsx")}"'})


@router.post("/{project_id}/fix-pack/snapshot")
def fix_pack_snapshot(project_id: int, db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    snap = take_snapshot(db, project_id, f"manual ({getattr(user, 'username', None) or 'local'})", current_issues(db, project_id))
    return {"taken_at": snap["taken_at"], "summary": snap["summary"]}
