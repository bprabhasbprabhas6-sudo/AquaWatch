"""User and role management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import Role, User
from ..schemas import RoleOut, UserCreate, UserOut, UserUpdate
from ..services.log_service import log_event
from ..utils.dependencies import get_admin_user, get_current_user, require_roles
from ..utils.security import hash_password
from .helpers import serialize_user

router = APIRouter(prefix="/api", tags=["Users & Roles"])

ALL_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)


@router.get("/roles", response_model=list[RoleOut])
def list_roles(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*ALL_ROLES)),
):
    return list(db.scalars(select(Role).order_by(Role.id)).all())


@router.get("/users", response_model=list[UserOut])
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Super Admin", "Water Department Admin")),
):
    return [
        serialize_user(user)
        for user in db.scalars(select(User).order_by(User.id).offset(skip).limit(limit)).all()
    ]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    if db.scalar(select(User).where(User.username == payload.username)):
        raise HTTPException(status_code=409, detail="Username already exists")
    if db.scalar(select(User).where(User.email == payload.email)):
        raise HTTPException(status_code=409, detail="Email already exists")
    role = db.get(Role, payload.role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="Role not found")

    user = User(
        username=payload.username,
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role_id=payload.role_id,
        is_active=payload.is_active,
        role=role,
    )
    db.add(user)
    log_event(db, f"User {user.username} created", module="users", user_id=current_user.id)
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.get("/users/{user_id}", response_model=UserOut)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Super Admin", "Water Department Admin")),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return serialize_user(user)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    data = payload.model_dump(exclude_unset=True)
    password = data.pop("password", None)
    for field in ("username", "email"):
        value = data.get(field)
        if value and db.scalar(select(User).where(getattr(User, field) == value, User.id != user_id)):
            raise HTTPException(status_code=409, detail=f"{field} already exists")
    if "role_id" in data and data["role_id"] is not None:
        if db.get(Role, data["role_id"]) is None:
            raise HTTPException(status_code=404, detail="Role not found")

    for field, value in data.items():
        if value is not None:
            setattr(user, field, value)
    if password:
        user.hashed_password = hash_password(password)

    log_event(db, f"User {user.username} updated", module="users", user_id=current_user.id)
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own account")
    user.is_active = False
    log_event(db, f"User {user.username} deactivated", module="users", user_id=current_user.id)
    db.commit()
    return None
