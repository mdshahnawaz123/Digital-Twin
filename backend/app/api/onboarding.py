"""T-022: Onboarding API (demo project seeding + server-persisted first-run guide state)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import account_link as al
from app.auth import get_current_user, require_authenticated, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.demo_project import ensure_demo_for_user, get_or_create_onboarding, is_outdated_demo
from app.models import Project, User

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


class EnsureDemoRequest(BaseModel):
    recreate: bool = False
    upgrade: bool = False   # replace an outdated demo with the current one (the old project is kept)


class GuideStateUpdate(BaseModel):
    guide_dismissed: Optional[bool] = None
    guide_step: Optional[int] = None


@router.get("")
def get_onboarding_state(
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
    _auth=Depends(require_authenticated),
):
    """Return onboarding & first-run guide state for the current user."""
    is_hosted = al.hosted()
    if not user:
        return {
            "hosted": is_hosted,
            "demo_seeded": False,
            "demo_project_id": None,
            "demo_exists": False,
            "demo_outdated": False,
            "guide_dismissed": True,
            "guide_step": 0,
        }
    rec = get_or_create_onboarding(db, user.id)
    db.commit()
    demo_proj = db.get(Project, rec.demo_project_id) if rec.demo_project_id else None
    demo_exists = bool(demo_proj is not None and demo_proj.org_id == user.org_id)
    return {
        "hosted": is_hosted,
        "demo_seeded": bool(rec.demo_seeded),
        "demo_project_id": demo_proj.id if demo_exists else None,
        "demo_exists": demo_exists,
        "demo_outdated": bool(demo_exists and is_outdated_demo(demo_proj)),
        "guide_dismissed": bool(rec.guide_dismissed) if is_hosted else True,
        "guide_step": int(rec.guide_step or 0),
    }


@router.post("/ensure-demo", dependencies=[Depends(verify_csrf)])
def ensure_demo_project(
    body: EnsureDemoRequest = EnsureDemoRequest(),
    db: Session = Depends(get_db),
    user: User = Depends(require_editor_or_admin),
):
    """Create the firm-isolated demo project once for a hosted user (0 credits). 404 in-house."""
    if not al.hosted():
        raise HTTPException(status_code=404, detail="Demo project seeding is only enabled in the web version")
    return ensure_demo_for_user(db, user, recreate=bool(body.recreate), upgrade=bool(body.upgrade))


@router.post("/guide", dependencies=[Depends(verify_csrf)])
def update_guide_state(
    body: GuideStateUpdate,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
    _auth=Depends(require_authenticated),
):
    """Persist first-run guide dismissal and step index on the server for the current user."""
    if not user:
        return {"ok": True, "guide_dismissed": bool(body.guide_dismissed), "guide_step": int(body.guide_step or 0)}
    rec = get_or_create_onboarding(db, user.id)
    if body.guide_dismissed is not None:
        rec.guide_dismissed = bool(body.guide_dismissed)
    if body.guide_step is not None:
        rec.guide_step = max(0, min(20, int(body.guide_step)))
    rec.updated_at = datetime.utcnow()
    db.commit()
    return {
        "ok": True,
        "guide_dismissed": bool(rec.guide_dismissed),
        "guide_step": int(rec.guide_step),
    }
