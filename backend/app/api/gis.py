"""G1: GIS export endpoint (editor/admin). The package is built locally and downloaded; nothing is uploaded."""
import re
import tempfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.account_link import charged
from app.auth import require_editor_or_admin
from app.database import get_db
from app.gis_export import GisExportError, build_package
from app.models import Project

router = APIRouter(prefix="/api/projects", tags=["gis"])


@router.post("/{project_id}/export/gis")
def export_gis(
    project_id: int,
    background: BackgroundTasks,
    epsg: int = Query(..., description="Target coordinate system, e.g. 3997 for WGS 84 / Dubai Local TM"),
    include_prices: bool = Query(False),
    include_ifc: bool = Query(True),
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
    _credit=Depends(charged("export gis"), scope="function"),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    role = getattr(user, "role", None)
    out = Path(tempfile.mkdtemp(prefix="mt_gis_")) / "package.zip"
    try:
        build_package(db, project_id, epsg, out, role=role, include_prices=include_prices, include_ifc=include_ifc)
    except GisExportError as e:
        raise HTTPException(status_code=400, detail=str(e))
    background.add_task(lambda: (out.unlink(missing_ok=True), out.parent.rmdir()))
    name = re.sub(r"[^\w\-.]", "_", project.name).strip("_") + f"_GIS_EPSG{epsg}.zip"
    return FileResponse(out, media_type="application/zip", filename=name)
