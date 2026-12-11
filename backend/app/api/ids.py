"""IDS checks: upload a buildingSMART .ids file to a project and check the latest models against it (app/ids.py)."""
import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_authenticated, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.ids import MAX_BYTES, IdsError, check, check_reference, parse_ids, reference_engine, report_xlsx
from app.models import IdsDocument, Project

router = APIRouter(prefix="/api/projects", tags=["ids"])


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _doc(db: Session, project_id: int, ids_id: int) -> IdsDocument:
    d = db.get(IdsDocument, ids_id)
    if d is None or d.project_id != project_id:
        raise HTTPException(status_code=404, detail="IDS file not found in this project")
    return d


def _out(d: IdsDocument) -> dict:
    return {"id": d.id, "title": d.title, "filename": d.filename, "specification_count": d.specification_count,
            "uploaded_by": d.uploaded_by, "created_at": d.created_at}


@router.get("/{project_id}/ids")
def list_ids(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return [{**_out(d), "reference_engine": reference_engine()} for d in db.query(IdsDocument).filter(IdsDocument.project_id == project_id).order_by(IdsDocument.id.desc())]


@router.post("/{project_id}/ids", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
async def upload_ids(project_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                     _e=Depends(require_editor_or_admin), user=Depends(get_current_user)):
    _project(db, project_id)
    name = (file.filename or "requirements.ids").replace("\\", "/").rsplit("/", 1)[-1][:200]
    if not name.lower().endswith((".ids", ".xml")):
        raise HTTPException(status_code=400, detail="Upload an IDS file (.ids or .xml)")
    data = await file.read(MAX_BYTES + 1)
    try:
        doc = parse_ids(data)
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The IDS file must be UTF-8 text")
    except IdsError as e:
        raise HTTPException(status_code=400, detail=str(e))
    d = IdsDocument(project_id=project_id, title=doc.title[:255], filename=name, xml=text,
                    specification_count=len(doc.specifications), uploaded_by=getattr(user, "username", "") or "",
                    created_at=datetime.utcnow())
    db.add(d)
    db.commit()
    db.refresh(d)
    return _out(d)


@router.delete("/{project_id}/ids/{ids_id}", dependencies=[Depends(verify_csrf)])
def delete_ids(project_id: int, ids_id: int, db: Session = Depends(get_db), _e=Depends(require_editor_or_admin)):
    db.delete(_doc(db, project_id, ids_id))
    db.commit()
    return {"status": "ok"}


def _report(db: Session, project_id: int, ids_id: int, engine: str = "masterplan") -> dict:
    d = _doc(db, project_id, ids_id)
    try:
        rep = check_reference(d.xml, db, project_id) if engine == "reference" else check(parse_ids(d.xml.encode("utf-8")), db, project_id)
    except IdsError as e:
        raise HTTPException(status_code=400, detail=str(e))
    rep["ids"] = _out(d)
    rep["checked_at"] = datetime.utcnow()
    return rep


@router.get("/{project_id}/ids/{ids_id}/report")
def ids_report(project_id: int, ids_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated),
               engine: str = Query("masterplan", pattern="^(masterplan|reference)$")):
    """engine=masterplan: Masterplan Twin's own reader on the extracted data (fast); engine=reference: IfcTester on
    the IFC files (every facet; slower on big models)."""
    return _report(db, project_id, ids_id, engine)


@router.get("/{project_id}/ids/{ids_id}/report.xlsx")
def ids_report_xlsx(project_id: int, ids_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated),
                    engine: str = Query("masterplan", pattern="^(masterplan|reference)$")):
    rep = _report(db, project_id, ids_id, engine)
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", rep["title"]).strip("_") or f"ids_{ids_id}"
    return Response(content=report_xlsx(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="IDS_check_{safe}.xlsx"', "Cache-Control": "private, no-store"})
