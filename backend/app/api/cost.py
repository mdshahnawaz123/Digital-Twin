"""C3: 5D cost API. Cost is confidential like prices: every route is editor/admin only (viewers get 403)."""
import re

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import require_editor_or_admin
from app.cost import CostError, cash_flow, cost_summary, export_xlsx, import_rates, load_rates, template_xlsx
from app.database import get_db
from app.models import Project
from app.uploads import read_limited

router = APIRouter(prefix="/api/projects", tags=["cost"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _name(p: Project, suffix: str) -> str:
    return re.sub(r"[^\w\-.]", "_", p.name).strip("_") + suffix


@router.get("/{project_id}/cost/template")
def cost_template(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    p = _project(db, project_id)
    return Response(template_xlsx(db, project_id), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{_name(p, "_rate_sheet_template.xlsx")}"'})


@router.post("/{project_id}/cost/rates/import")
async def cost_import(project_id: int, file: UploadFile = File(...), mode: str = Query("preview"),
                      db: Session = Depends(get_db), user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        return import_rates(db, project_id, await read_limited(file), file.filename or "rates.csv", mode.lower(),
                            getattr(user, "username", None) or "local")
    except CostError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/cost")
def cost_get(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    if not load_rates(db, project_id):
        return {"imported": False}
    try:
        return {"imported": True, **cost_summary(db, project_id)}
    except CostError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/cost/cashflow")
def cost_cashflow(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        return cash_flow(db, project_id)
    except CostError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/cost/export.xlsx")
def cost_export(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    p = _project(db, project_id)
    try:
        data = export_xlsx(db, project_id)
    except CostError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{_name(p, "_5D_cost.xlsx")}"'})
