"""Shared sensor-reading ingestion logic for REST and MQTT sources."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Pipeline, Sensor, SensorReading, WaterTank, Zone
from ..models.models import utcnow
from ..schemas import ReadingCreate


def create_reading_record(db: Session, payload: ReadingCreate) -> SensorReading:
    """Validate context, build and persist a SensorReading (flush only)."""
    sensor: Sensor | None = None
    if payload.sensor_id is not None:
        sensor = db.get(Sensor, payload.sensor_id)
        if sensor is None:
            raise HTTPException(status_code=404, detail="Sensor not found")
    elif payload.sensor_code:
        sensor = db.scalar(select(Sensor).where(Sensor.code == payload.sensor_code))
        if sensor is None:
            raise HTTPException(status_code=404, detail="Sensor code not found")

    pipeline_id = payload.pipeline_id or (sensor.pipeline_id if sensor else None)
    zone_id = payload.zone_id or (sensor.zone_id if sensor else None)
    if pipeline_id is not None:
        pipeline = db.get(Pipeline, pipeline_id)
        if pipeline is None:
            raise HTTPException(status_code=404, detail="Pipeline not found")
        zone_id = zone_id or pipeline.zone_id
    if zone_id is None:
        raise HTTPException(status_code=400, detail="Provide a sensor, pipeline or zone for the reading")
    if db.get(Zone, zone_id) is None:
        raise HTTPException(status_code=404, detail="Zone not found")

    is_valid = True
    quality_flag = "ok"
    flow_in = payload.flow_in_lpm
    flow_out = payload.flow_out_lpm
    if flow_in is not None and flow_out is not None:
        if flow_in <= 0 and flow_out > 0:
            is_valid = False
            quality_flag = "invalid_zero_input"
        elif flow_out > flow_in * 1.05:
            is_valid = False
            quality_flag = "flow_out_gt_in"
    if payload.pressure_bar is not None and payload.pressure_bar > 20:
        is_valid = False
        quality_flag = "pressure_out_of_range"

    reading = SensorReading(
        sensor_id=sensor.id if sensor else None,
        pipeline_id=pipeline_id,
        zone_id=zone_id,
        recorded_at=payload.recorded_at or utcnow(),
        flow_in_lpm=flow_in,
        flow_out_lpm=flow_out,
        pressure_bar=payload.pressure_bar,
        tank_level_pct=payload.tank_level_pct,
        volume_in_liters=payload.volume_in_liters,
        volume_out_liters=payload.volume_out_liters,
        source=payload.source,
        is_valid=is_valid,
        quality_flag=quality_flag,
        notes=payload.notes,
    )
    db.add(reading)

    if sensor:
        sensor.last_seen_at = reading.recorded_at
    if payload.tank_level_pct is not None:
        tank = db.scalar(select(WaterTank).where(WaterTank.zone_id == zone_id))
        if tank:
            tank.current_level_pct = payload.tank_level_pct
            tank.status = (
                "low"
                if payload.tank_level_pct < 30
                else "high"
                if payload.tank_level_pct > 90
                else "normal"
            )
            tank.updated_at = reading.recorded_at

    return reading
