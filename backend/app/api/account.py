"""Web version: the account service asks what somebody has here, and tells the Hub when they delete their account."""
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app import account_link as al
from app import erase
from app.auth import require_authenticated
from app.database import get_db, get_session_factory
from app.models import User

router = APIRouter(tags=["account"])
logger = logging.getLogger("masterplan.erase")


async def _asked_for(request: Request) -> str:
    """The account number in a request of the account service. Service key only (server to server); only in the web version."""
    if not al.hosted():
        raise HTTPException(status_code=404, detail="Not found")
    if not al.service_ok(request):
        raise HTTPException(status_code=401, detail="Bad service key")
    body = await request.json()
    uid = str((body or {}).get("user_id") or "")
    if not re.fullmatch(r"[a-f0-9]{32}", uid):
        raise HTTPException(status_code=400, detail="Bad user id")
    return uid


def _user(db: Session, uid: str):
    return db.query(User).filter(User.username == al.username_for(uid)).first()


@router.post("/internal/account-summary")
async def account_summary(request: Request, db: Session = Depends(get_db)):
    """How much would go if this person deleted their account."""
    uid = await _asked_for(request)
    user = _user(db, uid)
    return erase.summary(db, user) if user else {"counts": {"projects": 0, "models": 0, "links": 0, "elsewhere": 0}, "shared": []}


@router.post("/internal/delete-user")
async def delete_user(request: Request, db: Session = Depends(get_db)):
    """Removes the person with everything of theirs: sign-ins, memberships, their own firm with its projects and files, and their account
    number from other firms' projects. Can be asked again when it was interrupted."""
    uid = await _asked_for(request)
    al.forget_account(uid)
    user = _user(db, uid)
    if not user:
        return {"ok": True, "deleted": 0}
    try:
        n = await run_in_threadpool(erase.erase_user, db, user)
    except Exception as e:  # noqa: BLE001 - said to the account service, which lets the person try again
        db.rollback()
        logger.error("An account could not be deleted completely: %s", type(e).__name__, exc_info=True)
        raise HTTPException(status_code=500, detail="Not everything could be deleted. Ask again.")
    al.forget_account(uid)
    return {"ok": True, "deleted": n}


@router.get("/api/account/copy.zip")
def account_copy(user=Depends(require_authenticated)):
    """Web version: a person's own projects to keep, before they delete their account."""
    if not al.hosted() or user is None or not user.username.startswith("rea:"):
        raise HTTPException(status_code=404, detail="Not found")
    return StreamingResponse(erase.copy_of(get_session_factory(), user.id), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="ArchiTwin Hub projects.zip"', "Cache-Control": "no-store"})
