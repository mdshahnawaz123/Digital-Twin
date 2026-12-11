"""Facility management: asset register, warranties, planned maintenance, service log, maintenance tickets (app/fm.py)."""
import json
import re
import uuid
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_authenticated, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.fm import CONDITIONS, SERVICE_KINDS, register, register_xlsx
from app.handover import is_asset, latest_models
from app.models import Element, FmAsset, FmServiceLog, HandoverDocument, HandoverLink, Issue, Project

router = APIRouter(prefix="/api/projects", tags=["fm"])


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _element(db: Session, project_id: int, global_id: str) -> Element:
    mids = [m.id for m in latest_models(db, project_id)]
    el = (db.query(Element).filter(Element.model_id.in_(mids or [-1]), Element.global_id == global_id).first())
    if el is None or not is_asset(el.ifc_type):
        raise HTTPException(status_code=404, detail="No managed asset with this GlobalId in the latest models")
    return el


def _record(db: Session, project_id: int, global_id: str) -> FmAsset:
    a = db.query(FmAsset).filter(FmAsset.project_id == project_id, FmAsset.global_id == global_id).first()
    if a is None:
        a = FmAsset(project_id=project_id, global_id=global_id, notes="", updated_by="", updated_at=datetime.utcnow())
        db.add(a)
        db.flush()
    return a


def _user(user) -> str:
    return getattr(user, "username", "") or ""


@router.get("/{project_id}/fm/assets")
def assets(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated),
           state: Optional[str] = None):
    """The register. state: overdue | due_soon | warranty_expiring | warranty_expired | tickets (filters the list)."""
    _project(db, project_id)
    reg = register(db, project_id)
    flt = {"overdue": lambda r: r["service_state"] == "overdue", "due_soon": lambda r: r["service_state"] == "due_soon",
           "warranty_expiring": lambda r: r["warranty_state"] == "expiring",
           "warranty_expired": lambda r: r["warranty_state"] == "expired", "tickets": lambda r: r["open_tickets"] > 0}
    if state in flt:
        reg["assets"] = [r for r in reg["assets"] if flt[state](r)]
    return reg


@router.get("/{project_id}/fm/assets.xlsx")
def assets_xlsx(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = _project(db, project_id)
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", p.name).strip("_") or f"project_{project_id}"
    return Response(register_xlsx(register(db, project_id)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Asset_register_{safe}.xlsx"', "Cache-Control": "private, no-store"})


@router.get("/{project_id}/fm/assets/{global_id}")
def asset_detail(project_id: int, global_id: str, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    el = _element(db, project_id, global_id)
    row = next((r for r in register(db, project_id)["assets"] if r["global_id"] == global_id), None)
    a = db.query(FmAsset).filter(FmAsset.project_id == project_id, FmAsset.global_id == global_id).first()
    log = [] if a is None else [{"id": s.id, "service_date": s.service_date, "kind": s.kind, "note": s.note, "done_by": s.done_by}
                                for s in db.query(FmServiceLog).filter(FmServiceLog.asset_id == a.id).order_by(FmServiceLog.service_date.desc(), FmServiceLog.id.desc())]
    doc_ids = [d for (d,) in db.query(HandoverLink.document_id).filter(HandoverLink.project_id == project_id, HandoverLink.kind == "element",
                                                                      HandoverLink.global_id == global_id)]
    docs = [{"id": d.id, "title": d.title, "doc_type": d.doc_type} for d in db.query(HandoverDocument).filter(HandoverDocument.id.in_(doc_ids or [-1]))]
    tickets = []
    for i in db.query(Issue).filter(Issue.project_id == project_id, Issue.topic_type == "Maintenance").order_by(Issue.id.desc()):
        try:
            if any(e.get("global_id") == global_id for e in json.loads(i.linked_elements or "[]")):
                tickets.append({"id": i.id, "title": i.title, "status": i.status, "priority": i.priority, "created": i.creation_date})
        except ValueError:
            pass
    return {**(row or {}), "model_id": el.model_id, "service_log": log, "documents": docs, "tickets": tickets}


class AssetPatch(BaseModel):
    asset_tag: Optional[str] = Field(default=None, max_length=100)
    serial_number: Optional[str] = Field(default=None, max_length=100)
    installation_date: Optional[date] = None
    warranty_start: Optional[date] = None
    warranty_end: Optional[date] = None
    service_interval_months: Optional[int] = Field(default=None, ge=0, le=240)
    condition: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=4000)


@router.patch("/{project_id}/fm/assets/{global_id}", dependencies=[Depends(verify_csrf)])
def update_asset(project_id: int, global_id: str, req: AssetPatch, db: Session = Depends(get_db),
                 _e=Depends(require_editor_or_admin), user=Depends(get_current_user)):
    _project(db, project_id)
    _element(db, project_id, global_id)
    if req.condition not in (None, "") and req.condition not in CONDITIONS:
        raise HTTPException(status_code=400, detail=f"Condition must be one of: {', '.join(CONDITIONS)}")
    a = _record(db, project_id, global_id)
    data = req.model_dump(exclude_unset=True)
    ws, we = data.get("warranty_start", a.warranty_start), data.get("warranty_end", a.warranty_end)
    if ws and we and we < ws:
        raise HTTPException(status_code=400, detail="The warranty ends before it starts")
    for k, v in data.items():
        if k in ("asset_tag", "serial_number", "condition"):
            v = (v or "").strip() or None
        if k == "service_interval_months" and v == 0:
            v = None
        if k == "notes":
            v = v or ""
        setattr(a, k, v)
    a.updated_by, a.updated_at = _user(user), datetime.utcnow()
    db.commit()
    return asset_detail(project_id, global_id, db, None)


class ServiceIn(BaseModel):
    service_date: date
    kind: str = "planned"
    note: str = Field(default="", max_length=4000)


@router.post("/{project_id}/fm/assets/{global_id}/service", status_code=201, dependencies=[Depends(verify_csrf)])
def log_service(project_id: int, global_id: str, req: ServiceIn, db: Session = Depends(get_db),
                _e=Depends(require_editor_or_admin), user=Depends(get_current_user)):
    _project(db, project_id)
    _element(db, project_id, global_id)
    if req.kind not in SERVICE_KINDS:
        raise HTTPException(status_code=400, detail=f"Kind must be one of: {', '.join(SERVICE_KINDS)}")
    if req.service_date > date.today():
        raise HTTPException(status_code=400, detail="A service cannot be logged in the future")
    a = _record(db, project_id, global_id)
    db.add(FmServiceLog(project_id=project_id, asset_id=a.id, service_date=req.service_date, kind=req.kind, note=req.note,
                        done_by=_user(user), created_at=datetime.utcnow()))
    if req.kind in ("planned", "inspection") and (a.last_service_date is None or req.service_date > a.last_service_date):
        a.last_service_date = req.service_date  # a reactive repair does not reset the maintenance plan
    a.updated_by, a.updated_at = _user(user), datetime.utcnow()
    db.commit()
    return asset_detail(project_id, global_id, db, None)


class TicketIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: str = "normal"


@router.post("/{project_id}/fm/assets/{global_id}/ticket", status_code=201, dependencies=[Depends(verify_csrf)])
def raise_ticket(project_id: int, global_id: str, req: TicketIn, db: Session = Depends(get_db),
                 _e=Depends(require_editor_or_admin), user=Depends(get_current_user)):
    _project(db, project_id)
    el = _element(db, project_id, global_id)
    if req.priority not in ("low", "normal", "high", "critical"):
        raise HTTPException(status_code=400, detail="Priority must be low, normal, high or critical")
    i = Issue(guid=str(uuid.uuid4()), project_id=project_id, title=req.title.strip(), description=req.description,
              status="open", priority=req.priority, topic_type="Maintenance", creation_author=_user(user) or "fm",
              creation_date=datetime.utcnow(),
              linked_elements=json.dumps([{"model_id": el.model_id, "global_id": el.global_id, "ifc_type": el.ifc_type, "name": el.name}]))
    db.add(i)
    db.commit()
    return {"id": i.id, "guid": i.guid, "title": i.title, "status": i.status, "topic_type": i.topic_type}
