"""Handover pack: documents on elements and units, the COBie workbook, and QR label sheets.

Documents: warranties, O&M manuals, datasheets, certificates, as-built drawings. Stored in project storage (local or
S3) under the project's key; only safe file types; served as downloads (PDF and images inline) with nosniff.
QR labels open `…/?project=<id>&handover=unit:<key>` or `…&handover=el:<model>:<GlobalId>`. The address comes from
MT_PUBLIC_URL (the firm's server address, reachable from phones) or else the address this request came in on.
"""
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.account_link import charged
from app.auth import get_current_user, get_effective_role, require_authenticated, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.info_status import describe, is_published, state_of
from app.handover import DOC_TYPES, build_cobie, build_qr_pdf, is_asset, label_targets, latest_models
from app.models import Element, HandoverDocument, HandoverLink, Project, Unit
from app.storage import get_storage, project_key

router = APIRouter(prefix="/api/projects", tags=["handover"])

MAX_BYTES = 50 * 1024 * 1024
TYPES = {  # extension -> content type served (never the browser's claim)
    ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".dwg": "application/acad", ".txt": "text/plain", ".csv": "text/csv",
}
INLINE = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _doc(db: Session, project_id: int, document_id: int) -> HandoverDocument:
    d = db.get(HandoverDocument, document_id)
    if d is None or d.project_id != project_id:  # document_id is not checked by the firm guard: check it here
        raise HTTPException(status_code=404, detail="Not found")
    return d


def public_base(request: Request) -> str:
    return (os.getenv("MT_PUBLIC_URL") or "").strip().rstrip("/") or str(request.base_url).rstrip("/")


def _phone_reachable(base: str) -> bool:
    return not re.match(r"^https?://(127\.|localhost|\[::1\])", base)


class LinkIn(BaseModel):
    kind: str  # element | unit
    model_id: Optional[int] = None
    global_id: Optional[str] = Field(default=None, max_length=50)
    unit_key: Optional[str] = Field(default=None, max_length=100)


def _clean_links(db: Session, project_id: int, links: List[LinkIn]) -> List[HandoverLink]:
    model_ids = {m.id for m in latest_models(db, project_id)}
    out, seen = [], set()
    for ln in links[:500]:
        if ln.kind == "element":
            if ln.model_id not in model_ids or not ln.global_id:
                raise HTTPException(status_code=400, detail="An element link needs a model of this project and a GlobalId")
            e = db.query(Element).filter(Element.model_id == ln.model_id, Element.global_id == ln.global_id).first()
            if e is None:
                raise HTTPException(status_code=400, detail=f"Element {ln.global_id} is not in that model")
            key = ("element", ln.model_id, ln.global_id)
            label = (e.name or e.ifc_type)[:255]
        elif ln.kind == "unit":
            u = db.query(Unit).filter(Unit.project_id == project_id, Unit.unit_key == (ln.unit_key or "")).first()
            if u is None:
                raise HTTPException(status_code=400, detail=f"Unit '{ln.unit_key}' is not in this project's unit register")
            key = ("unit", None, u.unit_key)
            label = u.unit_key
        else:
            raise HTTPException(status_code=400, detail="A link is an element or a unit")
        if key in seen:
            continue
        seen.add(key)
        out.append(HandoverLink(project_id=project_id, kind=ln.kind, model_id=ln.model_id if ln.kind == "element" else None,
                                global_id=ln.global_id if ln.kind == "element" else None,
                                unit_key=key[2] if ln.kind == "unit" else None, label=label))
    return out


def _out(d: HandoverDocument, links: List[HandoverLink]) -> dict:
    return {"id": d.id, "title": d.title, "doc_type": d.doc_type, "doc_type_label": DOC_TYPES.get(d.doc_type, "Other"),
            "filename": d.filename, "content_type": d.content_type, "size": d.size, "uploaded_by": d.uploaded_by,
            "created_at": d.created_at, **describe(d), "links": [{"kind": ln.kind, "model_id": ln.model_id, "global_id": ln.global_id,
                                                   "unit_key": ln.unit_key, "label": ln.label} for ln in links]}


@router.get("/{project_id}/handover/summary")
def summary(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    docs = db.query(HandoverDocument).filter(HandoverDocument.project_id == project_id).all()
    links = db.query(HandoverLink).filter(HandoverLink.project_id == project_id).all()
    by_type: dict = {}
    by_state: dict = {}
    for d in docs:
        by_type[d.doc_type] = by_type.get(d.doc_type, 0) + 1
        st = state_of(d.info_status) or "not_set"
        by_state[st] = by_state.get(st, 0) + 1
    unit_keys = {u for (u,) in db.query(Unit.unit_key).filter(Unit.project_id == project_id)}
    units_with = {ln.unit_key for ln in links if ln.kind == "unit"} & unit_keys
    assets = 0
    for m in latest_models(db, project_id):
        for (t,) in db.query(Element.ifc_type).filter(Element.model_id == m.id):
            assets += is_asset(t)
    base = public_base(request)
    return {"documents": len(docs), "by_type": by_type, "by_state": by_state, "doc_types": DOC_TYPES,
            "units_total": len(unit_keys), "units_with_documents": len(units_with),
            "elements_with_documents": len({(ln.model_id, ln.global_id) for ln in links if ln.kind == "element"}),
            "assets_total": assets, "qr_base": base, "qr_phone_reachable": _phone_reachable(base)}


@router.get("/{project_id}/handover/documents")
def list_documents(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated),
                   model_id: Optional[int] = None, global_id: Optional[str] = None, unit_key: Optional[str] = None,
                   published_only: bool = False):
    """All documents of the project, or those linked to one element (model_id + global_id) or one unit.
    published_only: only documents with an ISO 19650 authorisation code (A, B, CR), as a client handover would."""
    _project(db, project_id)
    links = db.query(HandoverLink).filter(HandoverLink.project_id == project_id).all()
    by_doc: dict = {}
    for ln in links:
        by_doc.setdefault(ln.document_id, []).append(ln)
    docs = db.query(HandoverDocument).filter(HandoverDocument.project_id == project_id).order_by(HandoverDocument.id.desc()).all()
    if published_only:
        docs = [d for d in docs if is_published(d.info_status)]
    if global_id is not None or unit_key is not None:
        def match(ln):
            if unit_key is not None:
                return ln.kind == "unit" and ln.unit_key == unit_key
            return ln.kind == "element" and ln.global_id == global_id and (model_id is None or ln.model_id == model_id)
        docs = [d for d in docs if any(match(ln) for ln in by_doc.get(d.id, []))]
    return [_out(d, by_doc.get(d.id, [])) for d in docs]


@router.post("/{project_id}/handover/documents", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
async def upload_document(project_id: int, request: Request, file: UploadFile = File(...), title: str = Form(""),
                          doc_type: str = Form("other"), links: str = Form("[]"), db: Session = Depends(get_db),
                          user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    name = Path(file.filename or "document").name[:200]
    ext = Path(name).suffix.lower()
    if ext not in TYPES:
        raise HTTPException(status_code=400, detail=f"File type {ext or '(none)'} is not accepted. Use PDF, images, Word, Excel, DWG, TXT or CSV.")
    if doc_type not in DOC_TYPES:
        raise HTTPException(status_code=400, detail="Unknown document type")
    try:
        parsed = [LinkIn(**x) for x in json.loads(links or "[]")]
    except Exception:
        raise HTTPException(status_code=400, detail="Links must be a JSON list")
    new_links = _clean_links(db, project_id, parsed)
    h = hashlib.sha256()
    size = 0
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    try:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise HTTPException(status_code=413, detail="The file is larger than 50 MB")
            h.update(chunk)
            tmp.write(chunk)
        tmp.close()
        if size == 0:
            raise HTTPException(status_code=400, detail="The file is empty")
        d = HandoverDocument(project_id=project_id, title=(title.strip() or name)[:255], doc_type=doc_type, filename=name,
                             content_type=TYPES[ext], size=size, sha256=h.hexdigest(), storage_key="",
                             uploaded_by=getattr(user, "username", "") or "", created_at=datetime.utcnow())
        db.add(d)
        db.flush()
        d.storage_key = project_key(db, project_id, "handover", f"{d.id}_{d.sha256[:12]}{ext}")
        get_storage().put_file(d.storage_key, Path(tmp.name))
        for ln in new_links:
            ln.document_id = d.id
            db.add(ln)
        db.commit()
        db.refresh(d)
        return _out(d, new_links)
    except Exception:
        db.rollback()
        raise
    finally:
        try:
            tmp.close()
            os.unlink(tmp.name)
        except OSError:
            pass


class DocPatch(BaseModel):
    title: Optional[str] = Field(default=None, max_length=255)
    doc_type: Optional[str] = None
    links: Optional[List[LinkIn]] = None


@router.patch("/{project_id}/handover/documents/{document_id}", dependencies=[Depends(verify_csrf)])
def update_document(project_id: int, document_id: int, req: DocPatch, db: Session = Depends(get_db),
                    _u=Depends(require_editor_or_admin)):
    d = _doc(db, project_id, document_id)
    if req.title is not None and req.title.strip():
        d.title = req.title.strip()
    if req.doc_type is not None:
        if req.doc_type not in DOC_TYPES:
            raise HTTPException(status_code=400, detail="Unknown document type")
        d.doc_type = req.doc_type
    if req.links is not None:
        new_links = _clean_links(db, project_id, req.links)
        db.query(HandoverLink).filter(HandoverLink.document_id == d.id).delete()
        for ln in new_links:
            ln.document_id = d.id
            db.add(ln)
    db.commit()
    return _out(d, db.query(HandoverLink).filter(HandoverLink.document_id == d.id).all())


@router.delete("/{project_id}/handover/documents/{document_id}", dependencies=[Depends(verify_csrf)])
def delete_document(project_id: int, document_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    d = _doc(db, project_id, document_id)
    key = d.storage_key
    db.delete(d)
    db.commit()
    if key:
        get_storage().delete(key)
    return {"status": "ok"}


@router.get("/{project_id}/handover/documents/{document_id}/file")
def download_document(project_id: int, document_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    d = _doc(db, project_id, document_id)
    data = get_storage().read_bytes(d.storage_key)
    if data is None:
        raise HTTPException(status_code=404, detail="The file is missing from storage")
    ext = Path(d.filename).suffix.lower()
    disp = "inline" if ext in INLINE else "attachment"
    safe = re.sub(r'[^A-Za-z0-9._ -]', "_", d.filename)
    return Response(content=data, media_type=TYPES.get(ext, "application/octet-stream"), headers={
        "Content-Disposition": f'{disp}; filename="{safe}"', "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store"})


@router.get("/{project_id}/handover/cobie.xlsx")
def cobie(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated), _credit=Depends(charged("export cobie"), scope="function"),
          user=Depends(get_current_user), include: str = Query("assets", pattern="^(assets|all)$"),
          published_only: bool = False):
    p = _project(db, project_id)
    data, _summary = build_cobie(db, project_id, get_effective_role(request, db),
                                 getattr(user, "username", None) or "Masterplan Twin", include, published_only)
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", p.name).strip("_") or f"project_{project_id}"
    return Response(content=data, media_type=TYPES[".xlsx"],
                    headers={"Content-Disposition": f'attachment; filename="COBie_{safe}.xlsx"', "Cache-Control": "private, no-store"})


@router.get("/{project_id}/handover/qr-labels.pdf")
def qr_labels(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated),
              which: str = Query("units", pattern="^(units|documented)$")):
    p = _project(db, project_id)
    data = build_qr_pdf(p.name, public_base(request), project_id, label_targets(db, project_id, which))
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="QR_labels_{which}_{project_id}.pdf"', "Cache-Control": "private, no-store"})


@router.get("/{project_id}/handover/decisions.pdf")
def decisions_pdf(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Design decisions record (approved Decision Room decisions). Finance rows only for editors and admins."""
    from app.api.concepts import _can_see_money
    from app.api.decisions import decided_records
    from app.handover import build_decisions_pdf
    p = _project(db, project_id)
    money = _can_see_money(request, db)
    data = build_decisions_pdf(p.name, decided_records(db, project_id, money), money)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="design_decisions_{project_id}.pdf"', "Cache-Control": "private, no-store"})
