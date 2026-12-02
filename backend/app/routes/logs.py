"""System log endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import SystemLog, User
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/logs", tags=["System Logs"])

ADMIN_ROLES = ("Super Admin", "Water Department Admin", "Analyst")


@router.get("")
def list_logs(
    level: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*ADMIN_ROLES)),
):
    stmt = select(SystemLog).order_by(SystemLog.created_at.desc()).limit(limit)
    if level:
        stmt = stmt.where(SystemLog.level == level.upper())
    return [
        {
            "id": log.id,
            "level": log.level,
            "message": log.message,
            "module": log.module,
            "user_id": log.user_id,
            "context": log.context,
            "created_at": log.created_at,
        }
        for log in db.scalars(stmt).all()
    ]
