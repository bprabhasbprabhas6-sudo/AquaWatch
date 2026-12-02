"""Sensor data simulation engine.

All generated records are explicitly marked with ``source='simulation'`` so they
are never presented as real hardware measurements.
"""

from __future__ import annotations

import asyncio
import math
import random
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database.base import SessionLocal
from ..models import ConsumptionRecord, Pipeline, Sensor, SensorReading, WaterTank, Zone
from .log_service import log_event


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sensors_by_pipeline(db: Session) -> dict[int, dict[str, Sensor]]:
    sensors = list(db.scalars(select(Sensor)).all())
    mapping: dict[int, dict[str, Sensor]] = {}
    for sensor in sensors:
        if sensor.pipeline_id:
            mapping.setdefault(sensor.pipeline_id, {})[sensor.sensor_type] = sensor
    return mapping


def _zones_sensors(db: Session) -> dict[int, dict[str, Sensor]]:
    sensors = list(db.scalars(select(Sensor).where(Sensor.pipeline_id.is_(None))).all())
    mapping: dict[int, dict[str, Sensor]] = {}
    for sensor in sensors:
        if sensor.sensor_type == "level":
            mapping[sensor.zone_id] = sensor
    return mapping


def _base_loss(pipeline: Pipeline) -> float:
    # The seeded B-102 section is intentionally configured as a problematic demo pipe.
    if pipeline.code.upper() == "B-102":
        return 0.22
    rng = random.Random(pipeline.id * 7919 + 17)
    return 0.02 + rng.random() * 0.035


def _generate_value_set(
    pipeline: Pipeline,
    timestamp: datetime,
    interval_minutes: float,
    anomaly_rate: float,
    rng: random.Random,
) -> dict[str, float]:
    hour_angle = 2 * math.pi * timestamp.hour / 24
    daily_factor = 1.0 + 0.16 * math.sin(hour_angle - math.pi / 3) + 0.05 * math.cos(hour_angle * 2)
    base_flow = 85 + (pipeline.id % 5) * 14
    flow_in = max(25.0, base_flow * daily_factor + rng.gauss(0, 5))

    is_anomaly = rng.random() < anomaly_rate
    if pipeline.code.upper() == "B-102" and rng.random() < 0.32:
        is_anomaly = True

    loss = _base_loss(pipeline) + rng.gauss(0, 0.012)
    if is_anomaly:
        loss += 0.18 + rng.random() * 0.14
    loss = min(max(loss, 0.0), 0.62)
    flow_out = max(5.0, flow_in * (1 - loss))

    pressure = 3.1 + rng.gauss(0, 0.18) + 0.12 * math.cos(hour_angle)
    if is_anomaly:
        pressure -= 0.9 + rng.random() * 0.9
    pressure = max(0.4, pressure)

    minutes = max(1.0, interval_minutes)
    return {
        "flow_in_lpm": round(flow_in, 2),
        "flow_out_lpm": round(flow_out, 2),
        "pressure_bar": round(pressure, 2),
        "volume_in_liters": round(flow_in * minutes, 2),
        "volume_out_liters": round(flow_out * minutes, 2),
    }


def generate_readings(
    db: Session,
    *,
    hours: int = 24,
    interval_minutes: int = 60,
    anomaly_rate: float = 0.08,
    commit: bool = True,
    seed: int = 42,
) -> int:
    """Generate historical simulated readings and derived consumption records."""
    pipelines = list(db.scalars(select(Pipeline).where(Pipeline.status == "active")).all())
    if not pipelines:
        return 0

    rng = random.Random(seed)
    pipeline_sensors = _sensors_by_pipeline(db)
    zone_sensors = _zones_sensors(db)
    tanks = {
        tank.zone_id: tank
        for tank in db.scalars(select(WaterTank)).all()
    }
    tank_levels = {zone_id: tank.current_level_pct for zone_id, tank in tanks.items()}

    points = max(1, int(math.ceil(hours * 60 / interval_minutes)))
    end = utcnow().replace(minute=0, second=0, microsecond=0)
    consumption_totals: dict[tuple[int, Any], float] = {}
    created = 0

    for index in range(points):
        timestamp = end - timedelta(minutes=(points - 1 - index) * interval_minutes)

        for pipeline in pipelines:
            values = _generate_value_set(pipeline, timestamp, interval_minutes, anomaly_rate, rng)
            sensor = pipeline_sensors.get(pipeline.id, {}).get("flow_in")
            reading = SensorReading(
                sensor_id=sensor.id if sensor else None,
                pipeline_id=pipeline.id,
                zone_id=pipeline.zone_id,
                recorded_at=timestamp,
                source="simulation",
                quality_flag="ok",
                **values,
            )
            db.add(reading)
            created += 1
            if sensor:
                sensor.last_seen_at = timestamp

            key = (pipeline.zone_id, timestamp.date())
            consumption_totals[key] = consumption_totals.get(key, 0.0) + values["volume_out_liters"]

        for zone in db.scalars(select(Zone)).all():
            level_sensor = zone_sensors.get(zone.id)
            current = tank_levels.get(zone.id, 55.0)
            current = min(96.0, max(18.0, current + rng.gauss(0, 1.8)))
            tank_levels[zone.id] = current
            level_reading = SensorReading(
                sensor_id=level_sensor.id if level_sensor else None,
                pipeline_id=None,
                zone_id=zone.id,
                recorded_at=timestamp,
                tank_level_pct=round(current, 2),
                source="simulation",
                quality_flag="ok",
            )
            db.add(level_reading)
            created += 1
            if level_sensor:
                level_sensor.last_seen_at = timestamp
            if zone.id in tanks:
                tanks[zone.id].current_level_pct = round(current, 2)
                tanks[zone.id].status = (
                    "low" if current < 30 else "high" if current > 90 else "normal"
                )
                tanks[zone.id].updated_at = timestamp

    db.flush()

    existing = {
        (row.zone_id, row.recorded_at.date())
        for row in db.scalars(select(ConsumptionRecord)).all()
    }
    for (zone_id, day), total in consumption_totals.items():
        if (zone_id, day) in existing:
            continue
        db.add(
            ConsumptionRecord(
                zone_id=zone_id,
                recorded_at=datetime.combine(day, datetime.min.time()),
                consumed_liters=round(total, 2),
                source="derived",
            )
        )

    log_event(
        db,
        f"Generated {created} simulated sensor readings covering {hours} hours",
        module="simulation",
        context={"hours": hours, "interval_minutes": interval_minutes, "anomaly_rate": anomaly_rate},
    )
    if commit:
        db.commit()
    return created


def generate_tick(db: Session, *, commit: bool = True) -> int:
    """Create one immediate simulated reading for every active pipeline."""
    pipelines = list(db.scalars(select(Pipeline).where(Pipeline.status == "active")).all())
    if not pipelines:
        return 0

    rng = random.Random()
    pipeline_sensors = _sensors_by_pipeline(db)
    timestamp = utcnow()
    count = 0
    for pipeline in pipelines:
        values = _generate_value_set(
            pipeline, timestamp, settings.simulation_interval_seconds / 60, 0.05, rng
        )
        sensor = pipeline_sensors.get(pipeline.id, {}).get("flow_in")
        db.add(
            SensorReading(
                sensor_id=sensor.id if sensor else None,
                pipeline_id=pipeline.id,
                zone_id=pipeline.zone_id,
                recorded_at=timestamp,
                source="simulation",
                **values,
            )
        )
        if sensor:
            sensor.last_seen_at = timestamp
        count += 1
    db.flush()
    if commit:
        db.commit()
    return count


class SimulationRunner:
    """Process-level controller for the optional background simulation task."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        from .detection import analyze_all_pipelines

        while self._running:
            try:
                with SessionLocal() as db:
                    generate_tick(db, commit=False)
                    analyze_all_pipelines(db, minutes=180, commit=False)
                    db.commit()
            except Exception:  # pragma: no cover - keep the loop alive
                with SessionLocal() as db:
                    log_event(db, "Simulation tick failed", level="ERROR", module="simulation")
                    db.commit()
            await asyncio.sleep(max(2, settings.simulation_interval_seconds))


simulation_runner = SimulationRunner()
