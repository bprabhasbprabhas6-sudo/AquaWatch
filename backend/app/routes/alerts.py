"""Alert inbox and lifecycle endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import Alert, Pipeline, User, Zone
from ..models.models import utcnow
from ..schemas import AlertUpdate
from ..services.log_service import log_event
from ..services.realtime import realtime_manager
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/alerts", tags=["Alerts"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
WRITER_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager", "Maintenance Team")


def _serialize_alert(db: Session, alert: Alert) -> dict:
    pipeline = db.get(Pipeline, alert.pipeline_id) if alert.pipeline_id else None
    zone = db.get(Zone, alert.zone_id) if alert.zone_id else None
    return {
        "id": alert.id,
        "event_type": alert.event_type,
        "severity": alert.severity,
        "title": alert.title,
        "message": alert.message,
        "status": alert.status,
        "pipeline_id": alert.pipeline_id,
        "pipeline_code": pipeline.code if pipeline else None,
        "zone_id": alert.zone_id,
        "zone_name": zone.name if zone else None,
        "created_at": alert.created_at,
        "acknowledged_at": alert.acknowledged_at,
        "resolved_at": alert.resolved_at,
        "metadata": alert.meta,
    }


@router.get("")
def list_alerts(
    alert_status: str | None = Query(default=None, alias="status"),
    severity: str | None = None,
    event_type: str | None = None,
    pipeline_id: int | None = None,
    zone_id: int | None = None,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
    if alert_status:
        stmt = stmt.where(Alert.status == alert_status)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    if event_type:
        stmt = stmt.where(Alert.event_type == event_type)
    if pipeline_id is not None:
        stmt = stmt.where(Alert.pipeline_id == pipeline_id)
    if zone_id is not None:
        stmt = stmt.where(Alert.zone_id == zone_id)
    return [_serialize_alert(db, alert) for alert in db.scalars(stmt).all()]


@router.get("/{alert_id:int}")
def get_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return _serialize_alert(db, alert)


@router.patch("/{alert_id:int}")
def update_alert(
    alert_id: int,
    payload: AlertUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = payload.status
    if payload.status == "acknowledged" and not alert.acknowledged_at:
        alert.acknowledged_by = current_user.id
        alert.acknowledged_at = utcnow()
    if payload.status == "resolved":
        if not alert.acknowledged_at:
            alert.acknowledged_by = current_user.id
            alert.acknowledged_at = utcnow()
        alert.resolved_by = current_user.id
        alert.resolved_at = utcnow()
        if alert.leakage_event_id:
            from ..models import LeakageEvent

            event = db.get(LeakageEvent, alert.leakage_event_id)
            if event:
                event.status = "resolved"

    log_event(
        db,
        f"Alert {alert.id} marked {payload.status}",
        module="alerts",
        user_id=current_user.id,
        context={"alert_id": alert.id},
    )
    db.commit()
    db.refresh(alert)
    realtime_manager.notify(
        {"type": "refresh", "reason": "alert_updated", "alert_id": alert.id}
    )
    return _serialize_alert(db, alert)
