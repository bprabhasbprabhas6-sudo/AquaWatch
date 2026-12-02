"""Serialization helpers for ORM objects with computed fields."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Pipeline, SensorReading, User


def serialize_user(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role_id": user.role_id,
        "role_name": user.role.name if user.role else None,
        "is_active": user.is_active,
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
    }


def serialize_pipeline(db: Session, pipeline: Pipeline) -> dict[str, Any]:
    latest = db.scalar(
        select(SensorReading)
        .where(
            SensorReading.pipeline_id == pipeline.id,
            SensorReading.is_valid.is_(True),
        )
        .order_by(SensorReading.recorded_at.desc())
        .limit(1)
    )
    return {
        "id": pipeline.id,
        "zone_id": pipeline.zone_id,
        "code": pipeline.code,
        "name": pipeline.name,
        "diameter_mm": pipeline.diameter_mm,
        "length_m": pipeline.length_m,
        "material": pipeline.material,
        "status": pipeline.status,
        "installed_at": pipeline.installed_at,
        "created_at": pipeline.created_at,
        "zone_name": pipeline.zone.name if pipeline.zone else None,
        "latest_flow_in": latest.flow_in_lpm if latest else None,
        "latest_flow_out": latest.flow_out_lpm if latest else None,
        "latest_pressure": latest.pressure_bar if latest else None,
    }
