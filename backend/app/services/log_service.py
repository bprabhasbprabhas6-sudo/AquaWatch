"""Centralized system logging service."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models import SystemLog


def log_event(
    db: Session,
    message: str,
    *,
    level: str = "INFO",
    module: str | None = None,
    user_id: int | None = None,
    context: dict[str, Any] | None = None,
) -> SystemLog:
    """Add a structured log entry to the current session (flush only)."""
    entry = SystemLog(
        level=level.upper(),
        message=message,
        module=module,
        user_id=user_id,
        context=context or {},
    )
    db.add(entry)
    db.flush()
    return entry
