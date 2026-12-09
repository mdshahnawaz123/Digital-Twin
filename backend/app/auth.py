"""Masterplan Twin - Authentication, Authorization & Role-Based Access Control (Phase E).

Supported when MT_AUTH_ENABLED=true:
- Local user accounts in SQLite `users` table
- Passwords hashed with bcrypt
- Session tokens in HttpOnly + SameSite=Strict cookies
- CSRF protection for state-changing requests (X-CSRF-Token header)
- Account lockout after 5 consecutive failed attempts (5-minute lock)
- Configurable session expiry (default 12 hours)
- Roles: admin (full access), editor (upload/edit/import), viewer (read-only)
- Field-level visibility rules per role (default: viewer cannot see Live fields containing "Price")

When MT_AUTH_ENABLED=false (default):
- Bypasses auth checks and preserves original behaviour for all existing tests and unauthenticated workflows.
"""

import os
import secrets
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Union
import bcrypt
from fastapi import Request, HTTPException, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserSession


def hash_password(password: str) -> str:
    """Hashes a password using bcrypt with a salt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plain password against the stored bcrypt hash."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def is_auth_enabled() -> bool:
    """Checks if authentication is enabled via MT_AUTH_ENABLED environment variable."""
    val = os.getenv("MT_AUTH_ENABLED", "false").strip().lower()
    return val in ("true", "1", "yes")


def get_session_expiry_hours() -> int:
    """Gets session expiry duration in hours (default 12 hours)."""
    raw = os.getenv("MT_SESSION_EXPIRY_HOURS", "12").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return 12


def create_user_session(db: Session, user: User) -> UserSession:
    """Creates a new database session with a secure session token and CSRF token."""
    session_id = secrets.token_hex(32)
    csrf_token = secrets.token_hex(32)
    expires_at = datetime.utcnow() + timedelta(hours=get_session_expiry_hours())

    sess = UserSession(
        id=session_id,
        user_id=user.id,
        csrf_token=csrf_token,
        created_at=datetime.utcnow(),
        expires_at=expires_at,
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


def delete_user_session(db: Session, session_id: str) -> None:
    """Deletes a session on logout."""
    sess = db.query(UserSession).filter(UserSession.id == session_id).first()
    if sess:
        db.delete(sess)
        db.commit()


def get_current_session(request: Request, db: Session = Depends(get_db)) -> Optional[UserSession]:
    """Retrieves and validates the session from the session_id cookie."""
    if not is_auth_enabled():
        return None

    session_id = request.cookies.get("session_id")
    if not session_id:
        return None

    sess = db.query(UserSession).filter(UserSession.id == session_id).first()
    if not sess:
        return None

    # Check expiration
    if sess.expires_at < datetime.utcnow():
        db.delete(sess)
        db.commit()
        return None

    # web version: the session ends when the REA account session does (sign-out, disabled, deleted)
    from app.account_link import hosted, still_signed_in
    if hosted() and not still_signed_in(request, sess.user):
        db.delete(sess)
        db.commit()
        return None

    return sess


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    sess: Optional[UserSession] = Depends(get_current_session),
) -> Optional[User]:
    """Retrieves current authenticated user, or None if auth is disabled."""
    if not is_auth_enabled():
        return None

    if not sess:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    user = db.query(User).filter(User.id == sess.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    return user


def verify_csrf(request: Request, sess: Optional[UserSession] = Depends(get_current_session)) -> None:
    """Validates CSRF token for state-changing requests when auth is enabled."""
    if not is_auth_enabled():
        return

    # Safe HTTP methods do not require CSRF token
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return

    # Login and public auth endpoints are exempt
    if request.url.path in ("/api/auth/login", "/api/auth/status"):
        return

    # Bearer requests carry no session, so CSRF does not apply to them. A request that also carries a session cookie
    # is authenticated by that cookie on most routes, so it still needs the CSRF token (review 2026-12-08).
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer ") and not request.cookies.get("session_id"):
        return

    if not sess:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session required for CSRF validation",
        )

    # Check X-CSRF-Token header
    token = request.headers.get("X-CSRF-Token") or request.headers.get("x-csrf-token")
    if not token or token != sess.csrf_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token",
        )


def require_role(allowed_roles: Union[str, List[str]]):
    """Dependency that enforces role-based access control on routes."""
    if isinstance(allowed_roles, str):
        allowed_roles = [allowed_roles]

    def role_checker(
        request: Request,
        user: Optional[User] = Depends(get_current_user),
    ) -> Optional[User]:
        if not is_auth_enabled():
            return None

        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
            )

        # Platform F2 step 2: the role for THIS request (role in the active firm, or the guest role on the project),
        # set by the firm guard; the account role when the guard did not run
        role = getattr(request.state, "effective_role", None) or user.role
        if role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: role '{role}' lacks permission for this action (required: {', '.join(allowed_roles)})",
            )
        return user

    return role_checker


# Role hierarchy helpers
require_admin = require_role(["admin"])
require_editor_or_admin = require_role(["editor", "admin"])
require_authenticated = require_role(["viewer", "editor", "admin"])


def get_effective_role(request: Request, db: Session) -> Optional[str]:
    """Returns the effective role: None if auth disabled, otherwise 'admin', 'editor', or 'viewer'."""
    if not is_auth_enabled():
        return None
    session_id = request.cookies.get("session_id")
    if not session_id:
        return None
    # Platform F2 step 2: the per-request role set by the firm guard (role in the active firm / guest role)
    role = getattr(request.state, "effective_role", None)
    if role:
        return role
    sess = db.query(UserSession).filter(UserSession.id == session_id).first()
    if not sess or sess.expires_at < datetime.utcnow():
        return None
    user = db.query(User).filter(User.id == sess.user_id).first()
    return user.role if user else None


def is_field_allowed_for_role(role: Optional[str], pset: str, name: str) -> bool:
    """Returns True if the given property field is visible to the given role.

    Default rules:
    - 'viewer' cannot see Live fields whose name contains 'Price'.
    - 'viewer' cannot see Commercial/Sales fields 'Price' and 'Notes'.
    When role is None (auth disabled) or 'admin' or 'editor', all fields are visible.
    """
    if role is None or role in ("admin", "editor"):
        return True

    # Viewer role restrictions
    if role == "viewer":
        p_lower = (pset or "").lower()
        n_lower = (name or "").lower()
        if p_lower == "live" and "price" in n_lower:
            return False
        if p_lower in ("commercial", "unit_commercial", "sales", "unit", "units", ""):
            if "price" in n_lower or "note" in n_lower:
                return False

    return True


def sanitize_pset_dict_for_role(role: Optional[str], psets: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Strips fields from a property set dictionary that are hidden from the current role."""
    if role is None or role in ("admin", "editor"):
        return psets

    cleaned = {}
    for pset_name, props in psets.items():
        sub = {}
        for prop_name, val in props.items():
            if is_field_allowed_for_role(role, pset_name, prop_name):
                sub[prop_name] = val
        if sub or pset_name != "Live":
            cleaned[pset_name] = sub
    return cleaned
