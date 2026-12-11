"""T-023: Per-user UI preferences API (language & Arabic-Indic digits).

Works in both the in-house install and the hosted web version.
When sign-in is disabled (anonymous local user), returns and echoes defaults cleanly.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_authenticated, verify_csrf
from app.database import get_db
from app.models import User, UserPreference

router = APIRouter(prefix="/api/preferences", tags=["preferences"])

AllowedLang = Literal["en", "ar"]


class PreferencesUpdate(BaseModel):
    lang: Optional[AllowedLang] = None
    arabic_indic_digits: Optional[bool] = None


def _get_or_create_pref(db: Session, user_id: int) -> UserPreference:
    rec = db.query(UserPreference).filter(UserPreference.user_id == user_id).first()
    if rec is None:
        rec = UserPreference(user_id=user_id, lang=None, arabic_indic_digits=False)
        db.add(rec)
        db.flush()
    return rec


@router.get("")
def get_preferences(
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
    _auth=Depends(require_authenticated),
):
    """Return UI language and numeral preferences for the current user."""
    if not user:
        return {"lang": None, "arabic_indic_digits": False}
    rec = db.query(UserPreference).filter(UserPreference.user_id == user.id).first()
    if not rec:
        return {"lang": None, "arabic_indic_digits": False}
    return {
        "lang": rec.lang if rec.lang in ("en", "ar") else None,
        "arabic_indic_digits": bool(rec.arabic_indic_digits),
    }


@router.patch("", dependencies=[Depends(verify_csrf)])
def update_preferences(
    body: PreferencesUpdate,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
    _auth=Depends(require_authenticated),
):
    """Persist language and numeral preferences for the current user."""
    if not user:
        return {
            "ok": True,
            "lang": body.lang,
            "arabic_indic_digits": bool(body.arabic_indic_digits) if body.arabic_indic_digits is not None else False,
        }
    rec = _get_or_create_pref(db, user.id)
    if "lang" in body.model_fields_set:
        rec.lang = body.lang
    if body.arabic_indic_digits is not None:
        rec.arabic_indic_digits = bool(body.arabic_indic_digits)
    rec.updated_at = datetime.utcnow()
    db.commit()
    return {
        "ok": True,
        "lang": rec.lang,
        "arabic_indic_digits": bool(rec.arabic_indic_digits),
    }
