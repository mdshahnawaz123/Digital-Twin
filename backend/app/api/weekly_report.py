"""API router for Weekly Management Report (PDF + Excel)."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.account_link import charged
from app.auth import get_effective_role, require_authenticated
from app.database import get_db
from app.models import Project
from app.weekly_report import WeeklyReportError, build_weekly_report_data, export_excel, export_pdf

router = APIRouter(prefix="/api/projects", tags=["weekly_report"])


@router.get("/{project_id}/weekly-report.pdf")
def get_weekly_report_pdf(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)
    try:
        data = build_weekly_report_data(db, project_id, role=role)
        pdf_bytes = export_pdf(data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate weekly report PDF: {e}")

    safe_name = "".join(c for c in project.name if c.isalnum() or c in ("-", "_")).strip() or f"project_{project_id}"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Weekly_Report_{safe_name}.pdf"',
        },
    )


@router.get("/{project_id}/weekly-report.xlsx")
def get_weekly_report_xlsx(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
    _credit=Depends(charged("export weekly report"), scope="function"),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db)
    try:
        data = build_weekly_report_data(db, project_id, role=role)
        xlsx_bytes = export_excel(data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate weekly report Excel: {e}")

    safe_name = "".join(c for c in project.name if c.isalnum() or c in ("-", "_")).strip() or f"project_{project_id}"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Weekly_Report_{safe_name}.xlsx"',
        },
    )
