"""Web version: the account service tells Masterplan Twin when someone deletes their REA account."""
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import account_link as al
from app.database import get_db

router = APIRouter(tags=["account"])


@router.post("/internal/delete-user")
async def delete_user(request: Request, db: Session = Depends(get_db)):
    """Removes the person's Masterplan Twin user, sessions, memberships and the projects of their own firm.
    Service key only (server to server); only in the web version."""
    if not al.hosted():
        raise HTTPException(status_code=404, detail="Not found")
    if not al.service_ok(request):
        raise HTTPException(status_code=401, detail="Bad service key")
    body = await request.json()
    uid = str((body or {}).get("user_id") or "")
    if not re.fullmatch(r"[a-f0-9]{32}", uid):
        raise HTTPException(status_code=400, detail="Bad user id")
    from app.models import (
        Membership,
        Organisation,
        PendingCreditCharge,
        Project,
        User,
        UserOnboarding,
        UserPreference,
        UserSession,
    )
    user = db.query(User).filter(User.username == al.username_for(uid)).first()
    if not user:
        return {"ok": True, "deleted": 0}
    home = user.org_id
    others = db.query(User).filter(User.org_id == home, User.id != user.id).count() if home else 0
    n = 0
    if home and not others:                                   # their own firm: the projects go with them
        for p in db.query(Project).filter(Project.org_id == home).all():
            db.delete(p)
            n += 1
    db.query(UserOnboarding).filter(UserOnboarding.user_id == user.id).delete()
    db.query(UserPreference).filter(UserPreference.user_id == user.id).delete()
    db.query(PendingCreditCharge).filter(PendingCreditCharge.username == user.username).delete()
    db.query(UserSession).filter(UserSession.user_id == user.id).delete()
    db.query(Membership).filter(Membership.user_id == user.id).delete()
    db.delete(user)
    if home and not others:
        org = db.get(Organisation, home)
        if org:
            db.delete(org)
    db.commit()
    return {"ok": True, "deleted": n}
