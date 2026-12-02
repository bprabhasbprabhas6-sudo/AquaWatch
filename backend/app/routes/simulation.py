"""Simulation mode controls for demonstrations without IoT hardware."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import SensorReading, User
from ..schemas import SimulationRequest
from ..services.detection import analyze_all_pipelines
from ..services.mqtt_listener import mqtt_running
from ..services.realtime import realtime_manager
from ..services.simulation import (
    generate_readings,
    generate_tick,
    simulation_runner,
)
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/simulation", tags=["Simulation"])

DEMO_ROLES = ("Super Admin", "Water Department Admin", "Analyst")
CONTROL_ROLES = ("Super Admin", "Water Department Admin")


@router.get("/status")
def status(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*DEMO_ROLES)),
):
    total_readings = db.scalar(select(func.count(SensorReading.id))) or 0
    simulated_readings = (
        db.scalar(
            select(func.count(SensorReading.id)).where(SensorReading.source == "simulation")
        )
        or 0
    )
    return {
        "background_running": simulation_runner.running,
        "total_readings": total_readings,
        "simulated_readings": simulated_readings,
        "mqtt_running": mqtt_running(),
        "mode": "simulation",
    }


@router.post("/generate")
def generate(
    payload: SimulationRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*DEMO_ROLES)),
):
    if payload.tick:
        created = generate_tick(db, commit=False)
    else:
        created = generate_readings(
            db,
            hours=payload.hours,
            interval_minutes=payload.interval_minutes,
            anomaly_rate=payload.anomaly_rate,
            commit=False,
        )
    analyze_all_pipelines(db, minutes=180, commit=False)
    db.commit()
    realtime_manager.notify({"type": "refresh", "reason": "simulation_generated"})
    return {
        "readings_created": created,
        "message": "Simulated readings generated and analyzed",
    }


@router.post("/tick")
def tick(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*DEMO_ROLES)),
):
    created = generate_tick(db, commit=False)
    results = analyze_all_pipelines(db, minutes=180, commit=False)
    db.commit()
    realtime_manager.notify({"type": "refresh", "reason": "simulation_tick"})
    return {
        "readings_created": created,
        "leakage_flags": [result.as_dict() for result in results if result.is_leak],
    }


@router.post("/start")
async def start(
    _: User = Depends(require_roles(*CONTROL_ROLES)),
):
    await simulation_runner.start()
    return {"background_running": True}


@router.post("/stop")
async def stop(
    _: User = Depends(require_roles(*CONTROL_ROLES)),
):
    await simulation_runner.stop()
    return {"background_running": False}
