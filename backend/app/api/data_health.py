"""
Masterplan Twin - Phase D1: Data Health & Template Endpoints.
"""

from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project
from app.auth import require_authenticated
from app.data_health import calculate_data_health, generate_unit_schedule_template

router = APIRouter(prefix="/api/projects", tags=["data_health"])


@router.get(
    "/{project_id}/data-health",
    response_model=List[Dict[str, Any]],
    dependencies=[Depends(require_authenticated)],
)
def get_project_data_health(
    project_id: int,
    db: Session = Depends(get_db),
):
    """
    Returns model-by-model data health, room completeness, unit keys,
    georeferencing validation, and progress notes for gap closure.
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    return calculate_data_health(db, project_id)


@router.get(
    "/{project_id}/units/schedule-template.xlsx",
    dependencies=[Depends(require_authenticated)],
)
def download_unit_schedule_template(
    project_id: int,
    db: Session = Depends(get_db),
):
    """
    Generates and downloads the Excel unit schedule template in memory from current DB data:
    - Pre-filled known units
    - Per-level placeholder rows for missing models / storeys
    - Levels and Rules reference sheets
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    content = generate_unit_schedule_template(db, project_id)
    safe_name = "".join(c for c in project.name if c.isalnum() or c in ("-", "_")).strip() or "masterplan"
    filename = f"{safe_name}_unit_schedule_template.xlsx"

    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
