"""Maintenance record endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import Alert, MaintenanceRecord, Pipeline, User
from ..models.models import utcnow
from ..schemas import MaintenanceCreate, MaintenanceOut, MaintenanceUpdate
from ..services.log_service import log_event
from ..services.realtime import realtime_manager
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/maintenance", tags=["Maintenance"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
WRITER_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager", "Maintenance Team")

VALID_STATUSES = {"scheduled", "in_progress", "completed", "cancelled"}
VALID_PRIORITIES = {"low", "medium", "high", "critical"}


def _serialize(record: MaintenanceRecord) -> dict:
    return MaintenanceOut.model_validate(record).model_dump(mode="json")


@router.get("", response_model=list[MaintenanceOut])
def list_maintenance(
    pipeline_id: int | None = None,
    record_status: str | None = Query(default=None, alias="status"),
    priority: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(MaintenanceRecord).order_by(MaintenanceRecord.created_at.desc()).limit(limit)
    if pipeline_id is not None:
        stmt = stmt.where(MaintenanceRecord.pipeline_id == pipeline_id)
    if record_status:
        stmt = stmt.where(MaintenanceRecord.status == record_status)
    if priority:
        stmt = stmt.where(MaintenanceRecord.priority == priority)
    return [_serialize(record) for record in db.scalars(stmt).all()]


@router.post("", response_model=MaintenanceOut, status_code=status.HTTP_201_CREATED)
def create_maintenance(
    payload: MaintenanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    if db.get(Pipeline, payload.pipeline_id) is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    if payload.alert_id is not None and db.get(Alert, payload.alert_id) is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    if payload.status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid maintenance status")
    if payload.priority not in VALID_PRIORITIES:
        raise HTTPException(status_code=400, detail="Invalid maintenance priority")

    record = MaintenanceRecord(**payload.model_dump())
    db.add(record)
    log_event(
        db,
        f"Maintenance record created for pipeline #{payload.pipeline_id}",
        module="maintenance",
        user_id=current_user.id,
    )
    db.commit()
    db.refresh(record)
    realtime_manager.notify({"type": "refresh", "reason": "maintenance_created"})
    return _serialize(record)


@router.get("/{record_id:int}", response_model=MaintenanceOut)
def get_maintenance(
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    record = db.get(MaintenanceRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Maintenance record not found")
    return _serialize(record)


@router.patch("/{record_id:int}", response_model=MaintenanceOut)
def update_maintenance(
    record_id: int,
    payload: MaintenanceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    record = db.get(MaintenanceRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Maintenance record not found")

    data = payload.model_dump(exclude_unset=True)
    if data.get("status") and data["status"] not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid maintenance status")
    if data.get("priority") and data["priority"] not in VALID_PRIORITIES:
        raise HTTPException(status_code=400, detail="Invalid maintenance priority")

    for field, value in data.items():
        if value is not None:
            setattr(record, field, value)
    if data.get("status") == "in_progress" and not record.started_at:
        record.started_at = utcnow()
    if data.get("status") == "completed" and not record.completed_at:
        record.completed_at = utcnow()

    log_event(
        db,
        f"Maintenance record {record.id} updated",
        module="maintenance",
        user_id=current_user.id,
        context={"status": record.status},
    )
    db.commit()
    db.refresh(record)
    realtime_manager.notify({"type": "refresh", "reason": "maintenance_updated"})
    return _serialize(record)
