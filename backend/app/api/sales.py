"""Masterplan Twin - Sales & Commercial API Endpoints (Step S1)."""
from typing import Optional
import urllib.parse
import re
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import Response, StreamingResponse
import io
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project
from app.auth import get_effective_role, require_authenticated, require_editor_or_admin
from app.unit_rules import load_mapping, save_mapping
from app.unit_register import (
    build_unit_register,
    merge_excel_schedule,
    import_commercial_data,
    query_units,
    get_unit_by_key,
    get_availability_matrix,
    generate_availability_excel,
)
from app.uploads import read_limited

router = APIRouter(prefix="/api/projects", tags=["sales"])


@router.get("/{project_id}/units/mapping")
def get_unit_mapping(project_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """The unit mapping used to build the register (rules from S0), and where it comes from."""
    if not db.get(Project, project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    mapping, source = load_mapping(db, project_id)
    return {"source": source, "mapping": mapping}


@router.put("/{project_id}/units/mapping")
def put_unit_mapping(project_id: int, mapping: dict, db: Session = Depends(get_db),
                     _user=Depends(require_editor_or_admin)):
    """Save a project-specific unit mapping (validated); rebuild the register afterwards to apply it."""
    if not db.get(Project, project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        path = save_mapping(db, project_id, mapping)
    except (ValueError, Exception) as e:  # invalid rule kind or regex
        raise HTTPException(status_code=400, detail=f"Invalid mapping: {e}")
    return {"saved": path}



@router.post("/{project_id}/units/rebuild")
def rebuild_project_unit_register(
    project_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
):
    """Rebuilds the unit register from model tables for the project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    res = build_unit_register(db, project_id)
    return res


@router.get("/{project_id}/units")
def list_project_units(
    project_id: int,
    request: Request,
    building: Optional[str] = Query(None, description="Filter by building / tower"),
    storey: Optional[str] = Query(None, description="Filter by level / storey"),
    unit_type: Optional[str] = Query(None, description="Filter by unit type / typology"),
    status: Optional[str] = Query(None, description="Filter by sales status (available, reserved, sold, blocked)"),
    min_area: Optional[float] = Query(None, description="Minimum total area"),
    max_area: Optional[float] = Query(None, description="Maximum total area"),
    min_price: Optional[float] = Query(None, description="Minimum price"),
    max_price: Optional[float] = Query(None, description="Maximum price"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Lists units with joined commercial data, filters, and role-based field masking."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)

    res = query_units(
        db=db,
        project_id=project_id,
        role=role,
        building=building,
        storey=storey,
        unit_type=unit_type,
        status=status,
        min_area=min_area,
        max_area=max_area,
        min_price=min_price,
        max_price=max_price,
    )
    return res


@router.get("/{project_id}/units/{unit_key}")
def get_single_unit(
    project_id: int,
    unit_key: str,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Gets details for a single unit by unit key."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)
    unit = get_unit_by_key(db, project_id, unit_key, role=role)
    if not unit:
        raise HTTPException(status_code=404, detail=f"Unit '{unit_key}' not found in project {project_id}")
    return unit


@router.get("/{project_id}/units/{unit_key}/sheet.pdf")
def download_unit_reservation_sheet_pdf(
    project_id: int,
    unit_key: str,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Generates a 1-page A4 Buyer Reservation & RERA/DLD Area Schedule PDF for a single unit.
    Strictly masks commercial price and notes when called by a viewer role."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)
    unit = get_unit_by_key(db, project_id, unit_key, role=role)
    if not unit:
        raise HTTPException(status_code=404, detail=f"Unit '{unit_key}' not found in project {project_id}")

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    # Header bar
    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.rect(0, h - 76, w, 76, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, h - 38, f"{project.name} — Unit Reservation & Area Schedule")
    c.setFont("Helvetica", 10)
    c.drawString(40, h - 56, f"Unit Key: {unit['unit_key']}   |   Building: {unit['building']}   |   Storey: {unit['storey']}")

    # Unit Summary Box
    y = h - 115
    c.setFillColorRGB(0.1, 0.14, 0.22)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(40, y, f"1. Unit Identification & Typology ({unit['unit_key']})")
    y -= 24
    c.setFont("Helvetica", 11)
    c.drawString(48, y, f"Typology / Unit Type: {unit.get('unit_type') or 'Residential'}")
    y -= 18
    c.drawString(48, y, f"Building / Tower: {unit.get('building') or '-'}")
    y -= 18
    c.drawString(48, y, f"Level / Storey: {unit.get('storey') or '-'}")
    y -= 18
    c.drawString(48, y, f"Availability Status: {str(unit.get('status') or 'no_status').upper()}")

    # RERA / DLD Area Breakdown
    y -= 34
    c.setFont("Helvetica-Bold", 13)
    c.drawString(40, y, "2. Areas (as held in the unit register; not a RERA / DLD measurement)")
    y -= 24
    c.setFont("Helvetica", 11)
    c.drawString(48, y, f"Net Internal Area (NIA): {float(unit.get('internal_area') or 0.0):.2f} sq.m")
    y -= 18
    c.drawString(48, y, f"Balcony / Terrace Area: {float(unit.get('balcony_area') or 0.0):.2f} sq.m")
    y -= 18
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y, f"Total Sellable Area: {float(unit.get('total_area') or 0.0):.2f} sq.m")

    # Commercial Section (omitted for viewer role)
    if role != "viewer" and unit.get("price") is not None:
        y -= 34
        c.setFont("Helvetica-Bold", 13)
        c.drawString(40, y, "3. Commercial Summary (Confidential)")
        y -= 24
        c.setFont("Helvetica", 11)
        c.drawString(48, y, f"Listed Price: {float(unit['price']):,.0f} {unit.get('currency') or 'AED'}")
        if unit.get("notes"):
            y -= 18
            c.drawString(48, y, f"Notes: {unit['notes']}")

    # Footer
    c.setFont("Helvetica", 9)
    c.setFillColorRGB(0.4, 0.45, 0.55)
    c.drawString(40, 42, f"Source: {unit.get('source_note') or unit.get('key_source') or 'BIM Unit Register'} · Generated locally by Masterplan Twin")
    c.showPage()
    c.save()

    safe_key = re.sub(r"[^A-Za-z0-9_\-]", "_", unit_key)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Unit_{safe_key}_Sheet.pdf"', "Cache-Control": "private, no-store"},
    )


@router.post("/{project_id}/units/excel-schedule")
async def upload_unit_schedule(
    project_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
):
    """Merges an Excel or CSV unit schedule with priority: model-explicit > excel > model-inferred."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    file_bytes = await read_limited(file)
    filename = file.filename or "unit_schedule.xlsx"

    res = merge_excel_schedule(db, project_id, file_bytes, filename)
    return res


@router.post("/{project_id}/commercial/import")
async def import_commercial_file(
    project_id: int,
    file: UploadFile = File(...),
    mode: str = Query("preview", description="Import mode: 'preview' (in-memory validation) or 'commit' (save to database)"),
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
):
    """Imports commercial status and pricing data from CSV/Excel in PREVIEW or COMMIT mode."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    file_bytes = await read_limited(file)
    filename = file.filename or "commercial.csv"

    if mode.lower() not in ("preview", "commit"):
        raise HTTPException(status_code=400, detail="mode must be 'preview' or 'commit'")
    res = import_commercial_data(
        db=db,
        project_id=project_id,
        file_bytes=file_bytes,
        filename=filename,
        mode=mode.lower(),
        user_name=getattr(user, "username", None) or "local",
    )
    return res


@router.get("/{project_id}/sales/availability")
def get_project_availability(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Returns availability summary matrix (tower x typology x status)."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)
    matrix = get_availability_matrix(db, project_id, role=role)
    return matrix


@router.get("/{project_id}/sales/availability/export")
def export_project_availability(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Exports availability matrix and unit inventory to an Excel (.xlsx) workbook."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)
    excel_bytes = generate_availability_excel(db, project_id, role=role)

    safe_title = re.sub(r"[^\w\-_.]", "_", project.name).strip("_")
    filename = f"{safe_title}_Availability_Matrix.xlsx"
    encoded_filename = urllib.parse.quote(filename)

    return StreamingResponse(
        io.BytesIO(excel_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"},
    )

