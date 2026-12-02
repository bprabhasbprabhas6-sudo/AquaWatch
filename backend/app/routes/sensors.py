"""Sensor registry and sensor reading ingestion endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import Pipeline, Sensor, SensorReading, User, WaterTank, Zone
from ..models.models import utcnow
from ..schemas import (
    BulkReadingsCreate,
    ReadingCreate,
    ReadingOut,
    SensorCreate,
    SensorOut,
    SensorUpdate,
)
from ..services.detection import analyze_pipeline
from ..services.log_service import log_event
from ..services.realtime import realtime_manager
from ..utils.dependencies import require_roles
from .helpers import serialize_pipeline

router = APIRouter(prefix="/api/sensors", tags=["Sensors & Readings"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
WRITER_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager", "Maintenance Team")


def _serialize_reading(reading: SensorReading) -> dict:
    return ReadingOut.model_validate(reading).model_dump(mode="json")


def _build_reading(db: Session, payload: ReadingCreate) -> SensorReading:
    """Delegate to the shared ingestion service used by REST and MQTT."""
    from ..services.ingestion import create_reading_record

    return create_reading_record(db, payload)


# ---------------------------------------------------------------------------
# Sensor registry
# ---------------------------------------------------------------------------
@router.get("", response_model=list[SensorOut])
def list_sensors(
    zone_id: int | None = None,
    pipeline_id: int | None = None,
    sensor_type: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(Sensor).order_by(Sensor.id)
    if zone_id is not None:
        stmt = stmt.where(Sensor.zone_id == zone_id)
    if pipeline_id is not None:
        stmt = stmt.where(Sensor.pipeline_id == pipeline_id)
    if sensor_type:
        stmt = stmt.where(Sensor.sensor_type == sensor_type)
    return list(db.scalars(stmt).all())


@router.post("", response_model=SensorOut, status_code=status.HTTP_201_CREATED)
def create_sensor(
    payload: SensorCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    if db.scalar(select(Sensor).where(Sensor.code == payload.code)):
        raise HTTPException(status_code=409, detail="Sensor code already exists")
    if db.get(Zone, payload.zone_id) is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    if payload.pipeline_id is not None and db.get(Pipeline, payload.pipeline_id) is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    sensor = Sensor(**payload.model_dump())
    db.add(sensor)
    log_event(db, f"Sensor {sensor.code} registered", module="sensors", user_id=current_user.id)
    db.commit()
    db.refresh(sensor)
    return sensor


@router.get("/{sensor_id:int}", response_model=SensorOut)
def get_sensor(
    sensor_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    sensor = db.get(Sensor, sensor_id)
    if sensor is None:
        raise HTTPException(status_code=404, detail="Sensor not found")
    return sensor


@router.patch("/{sensor_id:int}", response_model=SensorOut)
def update_sensor(
    sensor_id: int,
    payload: SensorUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    sensor = db.get(Sensor, sensor_id)
    if sensor is None:
        raise HTTPException(status_code=404, detail="Sensor not found")
    data = payload.model_dump(exclude_unset=True)
    if data.get("pipeline_id") is not None and db.get(Pipeline, data["pipeline_id"]) is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    for field, value in data.items():
        setattr(sensor, field, value)
    log_event(db, f"Sensor {sensor.code} updated", module="sensors", user_id=current_user.id)
    db.commit()
    db.refresh(sensor)
    return sensor


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------
@router.get("/readings")
def list_readings(
    sensor_id: int | None = None,
    pipeline_id: int | None = None,
    zone_id: int | None = None,
    source: str | None = None,
    from_time: datetime | None = None,
    to_time: datetime | None = None,
    limit: int = Query(200, ge=1, le=5000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(SensorReading).order_by(SensorReading.recorded_at.desc()).limit(limit)
    if sensor_id is not None:
        stmt = stmt.where(SensorReading.sensor_id == sensor_id)
    if pipeline_id is not None:
        stmt = stmt.where(SensorReading.pipeline_id == pipeline_id)
    if zone_id is not None:
        stmt = stmt.where(SensorReading.zone_id == zone_id)
    if source:
        stmt = stmt.where(SensorReading.source == source)
    if from_time:
        stmt = stmt.where(SensorReading.recorded_at >= from_time)
    if to_time:
        stmt = stmt.where(SensorReading.recorded_at <= to_time)
    return [_serialize_reading(reading) for reading in db.scalars(stmt).all()]


@router.post("/readings", status_code=status.HTTP_201_CREATED)
def submit_reading(
    payload: ReadingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    reading = _build_reading(db, payload)
    log_event(
        db,
        f"Sensor reading submitted (source={payload.source})",
        module="ingestion",
        user_id=current_user.id,
        context={"pipeline_id": reading.pipeline_id, "zone_id": reading.zone_id},
    )
    db.commit()
    db.refresh(reading)

    detection = None
    if (
        reading.pipeline_id
        and reading.is_valid
        and (reading.flow_in_lpm is not None or reading.volume_in_liters is not None)
    ):
        pipeline = db.get(Pipeline, reading.pipeline_id)
        if pipeline:
            result = analyze_pipeline(db, pipeline, minutes=120, commit=True)
            detection = result.as_dict()

    realtime_manager.notify(
        {"type": "refresh", "reason": "sensor_reading", "pipeline_id": reading.pipeline_id}
    )
    return {"reading": _serialize_reading(reading), "detection": detection}


@router.post("/readings/bulk", status_code=status.HTTP_201_CREATED)
def submit_readings_bulk(
    payload: BulkReadingsCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    readings = [_build_reading(db, item) for item in payload.readings]
    log_event(
        db,
        f"{len(readings)} sensor readings submitted in bulk",
        module="ingestion",
        user_id=current_user.id,
    )
    db.commit()
    for reading in readings:
        db.refresh(reading)

    pipeline_ids = sorted({r.pipeline_id for r in readings if r.pipeline_id is not None})
    detections = []
    for pipeline_id in pipeline_ids:
        pipeline = db.get(Pipeline, pipeline_id)
        if pipeline:
            detections.append(analyze_pipeline(db, pipeline, minutes=180, commit=True).as_dict())

    realtime_manager.notify({"type": "refresh", "reason": "bulk_readings"})
    return {
        "created": len(readings),
        "readings": [_serialize_reading(reading) for reading in readings],
        "detections": detections,
    }


@router.get("/readings/{reading_id}")
def get_reading(
    reading_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    reading = db.get(SensorReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Reading not found")
    return _serialize_reading(reading)
