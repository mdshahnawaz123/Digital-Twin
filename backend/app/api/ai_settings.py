"""Platform F4: AI settings and usage for the caller's firm (firm admin), and the per-project AI switch."""
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.ai_gateway import ai_default_on, ai_refusal, firm_usage
from app.auth import require_admin, require_authenticated, verify_csrf
from app.database import get_db
from app.models import Organisation, Project
from app.tenancy import caller_firm_id, default_firm_id

router = APIRouter(tags=["ai-settings"])


def _firm(request: Request, db: Session) -> Organisation:
    fid = caller_firm_id(request, db)
    return db.get(Organisation, fid if fid is not None else default_firm_id(db))


def _out(org: Organisation) -> dict:
    return {"firm": org.name, "ai_enabled": org.ai_enabled, "effective": org.ai_enabled if org.ai_enabled is not None else ai_default_on(),
            "ai_monthly_token_budget": org.ai_monthly_token_budget}


@router.get("/api/firm/ai")
def get_firm_ai(request: Request, db: Session = Depends(get_db), _u=Depends(require_admin)):
    return _out(_firm(request, db))


@router.patch("/api/firm/ai", dependencies=[Depends(verify_csrf)])
def set_firm_ai(request: Request, body: dict = Body(...), db: Session = Depends(get_db), _u=Depends(require_admin)):
    org = _firm(request, db)
    if "ai_enabled" in body:
        v = body["ai_enabled"]
        if v is not None and not isinstance(v, bool):
            raise HTTPException(status_code=400, detail="ai_enabled must be true, false or null")
        org.ai_enabled = v
    if "ai_monthly_token_budget" in body:
        v = body["ai_monthly_token_budget"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 10_000_000_000):
            raise HTTPException(status_code=400, detail="ai_monthly_token_budget must be a whole number of tokens, or null")
        org.ai_monthly_token_budget = v
    db.commit()
    return _out(org)


@router.get("/api/firm/ai/usage")
def get_firm_ai_usage(request: Request, db: Session = Depends(get_db), _u=Depends(require_admin)):
    return firm_usage(db, _firm(request, db).id)


@router.get("/api/projects/{project_id}/ai")
def get_project_ai(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    r = ai_refusal(db, p)
    return {"ai_enabled": p.ai_enabled, "available": r is None, "reason": r}


@router.patch("/api/projects/{project_id}/ai", dependencies=[Depends(verify_csrf)])
def set_project_ai(project_id: int, body: dict = Body(...), db: Session = Depends(get_db), _u=Depends(require_admin)):
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    v: Optional[bool] = body.get("ai_enabled")
    if v is not None and not isinstance(v, bool):
        raise HTTPException(status_code=400, detail="ai_enabled must be true, false or null")
    p.ai_enabled = v
    db.commit()
    return {"ai_enabled": p.ai_enabled}
