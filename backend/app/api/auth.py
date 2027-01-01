"""Authentication API Endpoints (Phase E).

Endpoints:
- POST /api/auth/login: Authenticate user, verify lockout, set HttpOnly session cookie, return CSRF token
- POST /api/auth/logout: Invalidate session, clear cookie
- GET /api/auth/me: Get current authenticated user profile
- GET /api/auth/status: Public status query for UI to check if auth is enabled and who is logged in
"""

from datetime import datetime, timedelta
from urllib.parse import quote
from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserSession
from app.auth import (
    is_auth_enabled,
    verify_password,
    create_user_session,
    delete_user_session,
    get_current_session,
    get_current_user,
    get_session_expiry_hours,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    username: str
    role: str
    csrf_token: str


class AuthStatusResponse(BaseModel):
    auth_enabled: bool
    authenticated: bool
    username: Optional[str] = None
    role: Optional[str] = None
    csrf_token: Optional[str] = None
    # Platform F2 step 2: the firm this sign-in works in; `role` is the role IN that firm
    firm_id: Optional[int] = None
    firm_name: Optional[str] = None
    firm_count: Optional[int] = None  # home firm + memberships (the screen shows a firm switcher when > 1)
    # web version: sign-in and account through the shared REA account service
    hosted: bool = False
    sign_in_url: Optional[str] = None
    account_url: Optional[str] = None
    billing: Optional[dict] = None  # the person's own subscription: state, ends_at, url (nothing for local installs and share links)


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Logs in a user, setting HttpOnly + SameSite=Strict session cookie."""
    from app.account_link import hosted
    if hosted():   # the web version has no passwords: sign in with the ArchiTwin account
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign in with your ArchiTwin account.")
    username = req.username.strip()
    if username.lower().startswith("rea:"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    if username.lower().startswith("share:"):  # share-link accounts never sign in with a password
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    user = db.query(User).filter(User.username == username).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    # Check if locked
    if user.locked_until and user.locked_until > datetime.utcnow():
        rem_sec = int((user.locked_until - datetime.utcnow()).total_seconds())
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Account is locked due to too many failed login attempts. Try again in {rem_sec} seconds.",
        )

    # Verify password
    if not verify_password(req.password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= 5:
            user.locked_until = datetime.utcnow() + timedelta(minutes=5)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    # Login successful: reset attempts and lock
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()

    sess = create_user_session(db, user)

    # Set HttpOnly + SameSite=Strict cookie
    max_age_seconds = get_session_expiry_hours() * 3600
    response.set_cookie(
        key="session_id",
        value=sess.id,
        httponly=True,
        samesite="strict",
        secure=False,  # Local app over HTTP
        max_age=max_age_seconds,
        path="/",
    )

    return LoginResponse(
        username=user.username,
        role=user.role,
        csrf_token=sess.csrf_token,
    )


@router.get("/rea")
def rea_sign_in(request: Request, next: str = "/", db: Session = Depends(get_db)):
    """Web version: start a Masterplan Twin session from the REA account session (no password)."""
    from fastapi.responses import RedirectResponse
    from app import account_link as al
    if not al.hosted():
        raise HTTPException(status_code=404, detail="Not found")
    dest = next if next.startswith("/") and not next.startswith("//") and "\\" not in next else "/"
    st = al.account_status(request.cookies.get(al.SESSION_COOKIE))
    if not st:
        return RedirectResponse(al.login_url("/api/auth/rea?next=" + quote(dest, safe="")), status_code=303)
    user = al.ensure_user(db, st)
    sess = create_user_session(db, user)
    resp = RedirectResponse(dest, status_code=303)
    resp.set_cookie(key="session_id", value=sess.id, httponly=True, samesite="lax", secure=al.public_origin().startswith("https://"),
                    max_age=get_session_expiry_hours() * 3600, path="/")
    return resp


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db), sess: Optional[UserSession] = Depends(get_current_session)):
    """Logs out the user, invalidating the session in DB and clearing the cookie.
    Web version: the account session ends too (both apps), else the account would sign the person straight back in."""
    from app import account_link as al

    if sess and al.hosted() and not al.sign_out_account(request.cookies.get(al.SESSION_COOKIE)):
        raise HTTPException(status_code=503, detail="You are still signed in: the account service did not answer. Try again.")
    if sess:
        delete_user_session(db, sess.id)

    response.delete_cookie(key="session_id", path="/")
    return {"status": "ok", "message": "Successfully logged out"}


@router.get("/me")
def get_me(user: Optional[User] = Depends(get_current_user), sess: Optional[UserSession] = Depends(get_current_session)):
    """Returns details of the currently authenticated user."""
    if not is_auth_enabled():
        return {"auth_enabled": False, "authenticated": True, "username": "anonymous", "role": "admin", "csrf_token": None}

    if not user or not sess:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    return {
        "auth_enabled": True,
        "authenticated": True,
        "username": user.username,
        "role": user.role,
        "csrf_token": sess.csrf_token,
    }


@router.get("/status", response_model=AuthStatusResponse)
def get_status(request: Request, db: Session = Depends(get_db)):
    """Public status endpoint for frontend to check auth configuration and session state."""
    from app import account_link as al
    web = dict(hosted=True, sign_in_url="/api/auth/rea", account_url=al.account_url() + "/") if al.hosted() else {}
    auth_on = is_auth_enabled()
    if not auth_on:
        return AuthStatusResponse(
            auth_enabled=False,
            authenticated=True,
            username="anonymous",
            role="admin",
            csrf_token=None,
        )

    session_id = request.cookies.get("session_id")
    if not session_id:
        return AuthStatusResponse(auth_enabled=True, authenticated=False, **web)

    sess = db.query(UserSession).filter(UserSession.id == session_id).first()
    if not sess or sess.expires_at < datetime.utcnow():
        return AuthStatusResponse(auth_enabled=True, authenticated=False, **web)

    user = db.query(User).filter(User.id == sess.user_id).first()
    if not user or (al.hosted() and not al.still_signed_in(request, user)):
        return AuthStatusResponse(auth_enabled=True, authenticated=False, **web)

    from app.models import Membership, Organisation
    from app.tenancy import active_firm_id, role_in_firm

    firm = active_firm_id(db, user, sess)
    org = db.get(Organisation, firm)
    own = al.account_status(request.cookies.get(al.SESSION_COOKIE)) or {} if al.hosted() and user.username.startswith("rea:") else {}
    if own:
        web["billing"] = al.billing(own)
    extra = db.query(Membership).filter(Membership.user_id == user.id, Membership.org_id != user.org_id).count()
    return AuthStatusResponse(
        auth_enabled=True,
        authenticated=True,
        username=(al.display_name(own) if own or al.hosted() and user.username.startswith("rea:") else user.username),
        role=role_in_firm(db, user, firm) or user.role,
        csrf_token=sess.csrf_token,
        firm_id=firm,
        firm_name=org.name if org else None,
        firm_count=1 + extra,
        **web,
    )
