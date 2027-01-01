"""User Management API Endpoints (Phase E).

Accessible only to admin role.
Endpoints:
- GET /api/users: List all user accounts
- POST /api/users: Create a new user (admin, editor, or viewer)
- DELETE /api/users/{id}: Delete user account
- PATCH /api/users/{id}/role: Update user role
"""

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.tenancy import caller_firm_id, default_firm_id, user_firm_id
from app.models import User
from app.auth import require_admin, hash_password, verify_csrf

router = APIRouter(prefix="/api/users", tags=["users"])


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: str
    created_at: datetime
    locked: bool


class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "viewer"  # "admin", "editor", "viewer"


class UpdateRoleRequest(BaseModel):
    role: str


def _home_firm_only(request: Request, db: Session, user: User) -> None:
    """An admin may change or delete only accounts whose HOME firm is their active firm. A member from another firm
    is removed with DELETE /api/firm/members/{member_id}, which leaves their own account alone."""
    firm = caller_firm_id(request, db)
    if firm is not None and user_firm_id(db, user) != firm:
        raise HTTPException(status_code=400, detail="This person's account belongs to another firm; remove their membership instead")


@router.get("", response_model=List[UserOut])
def list_users(
    request: Request,
    db: Session = Depends(get_db),
    admin: Optional[User] = Depends(require_admin),
):
    """Lists the accounts whose home firm is the admin's active firm (admin only; all accounts when sign-in is off).
    People from other firms who are members are listed by GET /api/firm/members."""
    q = db.query(User)
    firm = caller_firm_id(request, db)
    if firm is not None:
        q = q.filter(User.org_id == firm)
    users = q.order_by(User.id).all()
    out = []
    for u in users:
        is_locked = bool(u.locked_until and u.locked_until > datetime.utcnow())
        out.append(UserOut(
            id=u.id,
            username=u.username,
            role=u.role,
            created_at=u.created_at,
            locked=is_locked,
        ))
    return out


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_user(
    req: CreateUserRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: Optional[User] = Depends(require_admin),
):
    """Creates a new user account (admin only). Not on the web version: people sign in there with their own account, by invitation."""
    from app.account_link import hosted

    if hosted():
        raise HTTPException(status_code=403, detail="On the web version, invite people by email in Firm: they sign in with their own account.")
    username = req.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="Username cannot be empty")
    if username.lower().startswith("share:") or ":" in username:
        raise HTTPException(status_code=400, detail="A username cannot contain ':'")
    if not req.password:
        raise HTTPException(status_code=400, detail="Password cannot be empty")
    if req.role not in ("admin", "editor", "viewer"):
        raise HTTPException(status_code=400, detail=f"Invalid role '{req.role}'. Must be admin, editor, or viewer.")

    existing = db.query(User).filter(User.username == username).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"User '{username}' already exists")

    new_user = User(
        username=username,
        password_hash=hash_password(req.password),
        role=req.role,
        org_id=caller_firm_id(request, db) or default_firm_id(db),  # F2: the admin's active firm
        created_at=datetime.utcnow(),
        failed_login_attempts=0,
        locked_until=None,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return UserOut(
        id=new_user.id,
        username=new_user.username,
        role=new_user.role,
        created_at=new_user.created_at,
        locked=False,
    )


@router.delete("/{user_id}", dependencies=[Depends(verify_csrf)])
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: Optional[User] = Depends(require_admin),
):
    """Deletes a user account (admin only)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    _home_firm_only(request, db, user)

    if admin and admin.id == user.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")

    db.delete(user)
    db.commit()
    return {"status": "ok", "message": f"User '{user.username}' deleted"}


@router.patch("/{user_id}/role", dependencies=[Depends(verify_csrf)])
def update_user_role(
    user_id: int,
    req: UpdateRoleRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: Optional[User] = Depends(require_admin),
):
    """Updates user role (admin only)."""
    if req.role not in ("admin", "editor", "viewer"):
        raise HTTPException(status_code=400, detail="Invalid role. Must be admin, editor, or viewer.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    _home_firm_only(request, db, user)

    user.role = req.role
    db.commit()
    return {"status": "ok", "username": user.username, "role": user.role}
