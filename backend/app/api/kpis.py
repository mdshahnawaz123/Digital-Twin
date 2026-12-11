"""
Masterplan Twin - Phase M1: Management Dashboard API Endpoints.
"""

from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import io

from app.database import get_db
from app.auth import require_authenticated, require_editor_or_admin, get_effective_role, is_field_allowed_for_role
from app.models import Project
from app.kpis import (
    calculate_project_kpis,
    create_kpi_snapshot,
    get_kpi_history,
    generate_kpis_excel,
    generate_kpis_pdf,
)

router = APIRouter(tags=["kpis"])


@router.get("/api/projects/{project_id}/kpis")
def get_project_kpis(
    project_id: int,
    building: Optional[str] = Query(None, description="Optional building/tower filter"),
    storey: Optional[str] = Query(None, description="Optional storey/level filter"),
    db: Session = Depends(get_db),
    user=Depends(require_authenticated),
) -> Dict[str, Any]:
    """
    Returns executive management KPIs across areas, units, sales, model health, and freshness.
    Masks commercial value fields for viewer role.
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    role = user.get("role") if isinstance(user, dict) else getattr(user, "role", None)
    return calculate_project_kpis(db, project_id, building=building, storey=storey, role=role)


@router.get("/api/projects/{project_id}/kpis/history")
def get_project_kpi_history(
    project_id: int,
    metric: str = Query("sold_pct", description="Metric to track: sold_pct | sold_count | total_units | model_health_score | total_value"),
    building: Optional[str] = Query(None, description="Optional building/tower filter"),
    db: Session = Depends(get_db),
    user=Depends(require_authenticated),
) -> List[Dict[str, Any]]:
    """
    Returns historical trend points across append-only KPI snapshots.
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    role = user.get("role") if isinstance(user, dict) else getattr(user, "role", None)
    if metric == "total_value" and not is_field_allowed_for_role(role, "commercial", "price"):
        # snapshots store the full view; the value trend is a price field and follows the price rule
        raise HTTPException(status_code=403, detail="Your role cannot see sales values")
    return get_kpi_history(db, project_id, metric=metric, building=building)


@router.post("/api/projects/{project_id}/kpis/snapshot", status_code=status.HTTP_201_CREATED)
def trigger_kpi_snapshot(
    project_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
) -> Dict[str, Any]:
    """
    Creates an on-demand KPI snapshot (editor/admin only).
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    user_name = user.get("username") if isinstance(user, dict) else getattr(user, "username", "editor")
    kpis = calculate_project_kpis(db, project_id, role="admin")
    snap = create_kpi_snapshot(db, project_id, taken_by=user_name, reason="manual", kpi_data=kpis)

    return {
        "status": "success",
        "snapshot_id": snap.id,
        "taken_at": snap.taken_at.isoformat(),
        "taken_by": snap.taken_by,
        "reason": snap.reason,
    }


@router.get("/api/projects/{project_id}/kpis/export.xlsx")
def export_kpis_excel(
    project_id: int,
    building: Optional[str] = Query(None),
    storey: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user=Depends(require_authenticated),
):
    """
    Exports multi-sheet Excel (.xlsx) matching API KPIs.
    Omits price fields for viewer role.
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    role = user.get("role") if isinstance(user, dict) else getattr(user, "role", None)
    kpis = calculate_project_kpis(db, project_id, building=building, storey=storey, role=role)
    excel_bytes = generate_kpis_excel(kpis, role=role)

    filename = f"kpis_project_{project_id}.xlsx"
    return StreamingResponse(
        io.BytesIO(excel_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/projects/{project_id}/kpis/summary.pdf")
def export_kpis_pdf(
    project_id: int,
    building: Optional[str] = Query(None),
    storey: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user=Depends(require_authenticated),
):
    """
    Exports clean, 1-page A4 PDF summary.
    Omits price fields for viewer role.
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    role = user.get("role") if isinstance(user, dict) else getattr(user, "role", None)
    kpis = calculate_project_kpis(db, project_id, building=building, storey=storey, role=role)
    pdf_bytes = generate_kpis_pdf(kpis, role=role)

    filename = f"kpi_summary_project_{project_id}.pdf"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
