"""
API routes for Space and Area Dashboard and Excel export.
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import urllib.parse

from app.database import get_db
from app.models import Project
from app.schemas import SpacesDashboardResponse
from app.areas import get_spaces_dashboard_data, export_spaces_excel
from app.auth import require_authenticated

router = APIRouter(prefix="/api/projects", tags=["spaces"])


@router.get("/{project_id}/spaces/dashboard", response_model=SpacesDashboardResponse)
def get_project_spaces_dashboard(
    project_id: int,
    dataset: Optional[str] = Query("rooms", description="Dataset: 'rooms' (default) or 'areas'"),
    scheme: Optional[str] = Query(None, description="Optional Area Scheme filter for dataset='areas'"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """
    Returns aggregated space areas grouped by building, storey, department, and category,
    along with totals, counts, area source attribution, and full space inventory.
    Keeps Rooms and Revit Areas in separate datasets (never summed together).
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    try:
        return get_spaces_dashboard_data(db, project_id, dataset=dataset or "rooms", scheme=scheme)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}/spaces/export-excel")
def export_project_spaces_excel(
    project_id: int,
    dataset: Optional[str] = Query("rooms", description="Dataset: 'rooms' (default) or 'areas'"),
    scheme: Optional[str] = Query(None, description="Optional Area Scheme filter"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """
    Exports a professional two-sheet Excel workbook of the project's space schedule:
    - Sheet 1: Space/Area Inventory with IDs, buildings, storeys, departments, categories, and sources
    - Sheet 2: Area Summary with breakdowns by building, level, department, and category
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    try:
        mode_str = "areas" if dataset == "areas" else "rooms"
        excel_io = export_spaces_excel(db, project_id, dataset=dataset or "rooms", scheme=scheme)
        safe_name = urllib.parse.quote(project.name.replace(" ", "_"))
        filename = f"{safe_name}_{mode_str}_schedule.xlsx"

        return StreamingResponse(
            excel_io,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
