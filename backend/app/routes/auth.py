"""Authentication, profile and password reset endpoints."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import User
from ..schemas import (
    LoginRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProfileUpdate,
    TokenResponse,
    UserOut,
)
from ..services.log_service import log_event
from ..utils.dependencies import get_current_user
from ..utils.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from .helpers import serialize_user

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse, summary="Log in and receive a JWT")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(
        select(User).where((User.username == payload.username) | (User.email == payload.username))
    )
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password"
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive")

    from ..models.models import utcnow

    user.last_login_at = utcnow()
    token = create_access_token({"sub": str(user.id), "role": user.role.name if user.role else ""})
    log_event(db, f"User {user.username} logged in", module="auth", user_id=user.id)
    db.commit()
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.get("/me", response_model=UserOut, summary="Get current user profile")
def read_me(current_user: User = Depends(get_current_user)):
    return serialize_user(current_user)


@router.put("/me", response_model=UserOut, summary="Update current user profile")
def update_me(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    data = payload.model_dump(exclude_unset=True)
    for field in ("username", "email"):
        value = data.get(field)
        if value and db.scalar(select(User).where(getattr(User, field) == value, User.id != current_user.id)):
            raise HTTPException(status_code=409, detail=f"{field} is already in use")
    for field, value in data.items():
        setattr(current_user, field, value)
    log_event(db, f"User {current_user.username} updated profile", module="auth", user_id=current_user.id)
    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user)


@router.post("/forgot-password", summary="Request a password reset token (demo mode)")
def forgot_password(payload: PasswordResetRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email))
    if not user:
        # Do not reveal whether the account exists.
        return {"message": "If the account exists, a reset token has been generated"}

    from ..models.models import utcnow

    token = secrets.token_urlsafe(32)
    user.reset_token = hashlib.sha256(token.encode("utf-8")).hexdigest()
    user.reset_token_expires_at = utcnow() + timedelta(minutes=30)
    log_event(db, f"Password reset requested for {user.username}", module="auth", user_id=user.id)
    db.commit()
    return {
        "message": "If the account exists, a reset token has been generated",
        "reset_token": token,
        "expires_in_minutes": 30,
    }


@router.post("/reset-password", summary="Reset password with a valid token")
def reset_password(payload: PasswordResetConfirm, db: Session = Depends(get_db)):
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    user = db.scalar(select(User).where(User.reset_token == token_hash))
    if not user or not user.reset_token_expires_at:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    from ..models.models import utcnow

    if user.reset_token_expires_at < utcnow():
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user.hashed_password = hash_password(payload.new_password)
    user.reset_token = None
    user.reset_token_expires_at = None
    log_event(db, f"Password reset completed for {user.username}", module="auth", user_id=user.id)
    db.commit()
    return {"message": "Password reset successful"}
