"""Platform: read the audit trail of the caller's firm (firm admin only). No route changes or deletes entries."""
import csv
import io
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.database import get_db
from app.models import AuditEntry
from app.tenancy import caller_firm_id, default_firm_id

router = APIRouter(tags=["audit"])
FIELDS = ("id", "at", "username", "method", "action", "project_id", "object_ids", "status")


def _query(request: Request, db: Session, action: Optional[str], project_id: Optional[int]):
    firm = caller_firm_id(request, db)
    q = db.query(AuditEntry).filter(AuditEntry.org_id == (firm if firm is not None else default_firm_id(db)))
    if action:
        q = q.filter(AuditEntry.action.contains(action))
    if project_id is not None:
        q = q.filter(AuditEntry.project_id == project_id)
    return q


def _row(e: AuditEntry) -> dict:
    d = {f: getattr(e, f) for f in FIELDS}
    d["at"] = e.at.isoformat(timespec="seconds") + "Z"
    return d


@router.get("/api/firm/audit")
def list_audit(request: Request, limit: int = Query(100, ge=1, le=1000), before_id: Optional[int] = None,
               action: Optional[str] = None, project_id: Optional[int] = None,
               db: Session = Depends(get_db), _u=Depends(require_admin)):
    q = _query(request, db, action, project_id)
    if before_id is not None:
        q = q.filter(AuditEntry.id < before_id)
    rows = q.order_by(AuditEntry.id.desc()).limit(limit).all()
    return {"entries": [_row(e) for e in rows], "next_before_id": rows[-1].id if len(rows) == limit else None}


@router.get("/api/firm/audit.csv")
def audit_csv(request: Request, action: Optional[str] = None, project_id: Optional[int] = None,
              db: Session = Depends(get_db), _u=Depends(require_admin)):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS)
    w.writeheader()
    for e in _query(request, db, action, project_id).order_by(AuditEntry.id.asc()).yield_per(1000):
        w.writerow(_row(e))
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="audit_log.csv"'})
