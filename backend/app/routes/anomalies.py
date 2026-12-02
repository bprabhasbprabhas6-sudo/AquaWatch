"""Anomaly records endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import Anomaly, Pipeline, User, Zone
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/anomalies", tags=["Anomaly Detection"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)


@router.get("")
def list_anomalies(
    pipeline_id: int | None = None,
    zone_id: int | None = None,
    is_anomaly: bool | None = None,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(Anomaly).order_by(Anomaly.detected_at.desc()).limit(limit)
    if pipeline_id is not None:
        stmt = stmt.where(Anomaly.pipeline_id == pipeline_id)
    if zone_id is not None:
        stmt = stmt.where(Anomaly.zone_id == zone_id)
    if is_anomaly is not None:
        stmt = stmt.where(Anomaly.is_anomaly.is_(is_anomaly))

    items = []
    for anomaly in db.scalars(stmt).all():
        pipeline = db.get(Pipeline, anomaly.pipeline_id) if anomaly.pipeline_id else None
        zone = db.get(Zone, anomaly.zone_id) if anomaly.zone_id else None
        items.append(
            {
                "id": anomaly.id,
                "pipeline_id": anomaly.pipeline_id,
                "pipeline_code": pipeline.code if pipeline else None,
                "zone_id": anomaly.zone_id,
                "zone_name": zone.name if zone else None,
                "reading_id": anomaly.reading_id,
                "anomaly_type": anomaly.anomaly_type,
                "score": round(anomaly.score, 3),
                "is_anomaly": anomaly.is_anomaly,
                "model": anomaly.model,
                "details": anomaly.details,
                "detected_at": anomaly.detected_at,
            }
        )
    return items
