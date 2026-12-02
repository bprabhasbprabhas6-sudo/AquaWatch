"""Water tank monitoring endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import SensorReading, User, WaterTank, Zone
from ..models.models import utcnow
from ..schemas import TankCreate, TankOut, TankUpdate
from ..services.log_service import log_event
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/tanks", tags=["Water Tanks"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
WRITER_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager")


def _serialize(tank: WaterTank) -> dict:
    zone = tank.zone
    return {
        "id": tank.id,
        "zone_id": tank.zone_id,
        "zone_name": zone.name if zone else None,
        "code": tank.code,
        "name": tank.name,
        "capacity_liters": tank.capacity_liters,
        "current_level_pct": tank.current_level_pct,
        "status": tank.status,
        "updated_at": tank.updated_at,
    }


def _level_status(level: float) -> str:
    return "low" if level < 30 else "high" if level > 90 else "normal"


@router.get("", response_model=list[TankOut])
def list_tanks(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return [_serialize(tank) for tank in db.scalars(select(WaterTank).order_by(WaterTank.id)).all()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_tank(
    payload: TankCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    if db.get(Zone, payload.zone_id) is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    if db.scalar(select(WaterTank).where(WaterTank.code == payload.code)):
        raise HTTPException(status_code=409, detail="Tank code already exists")
    tank = WaterTank(
        **payload.model_dump(),
        status=_level_status(payload.current_level_pct),
    )
    db.add(tank)
    log_event(db, f"Water tank {tank.code} registered", module="tanks", user_id=current_user.id)
    db.commit()
    db.refresh(tank)
    return _serialize(tank)


@router.get("/{tank_id:int}")
def get_tank(
    tank_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    tank = db.get(WaterTank, tank_id)
    if tank is None:
        raise HTTPException(status_code=404, detail="Tank not found")
    return _serialize(tank)


@router.patch("/{tank_id:int}")
def update_tank(
    tank_id: int,
    payload: TankUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    tank = db.get(WaterTank, tank_id)
    if tank is None:
        raise HTTPException(status_code=404, detail="Tank not found")

    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if value is not None:
            setattr(tank, field, value)
    if data.get("current_level_pct") is not None and data.get("status") is None:
        tank.status = _level_status(float(data["current_level_pct"]))
    tank.updated_at = utcnow()

    log_event(db, f"Water tank {tank.code} updated", module="tanks", user_id=current_user.id)
    db.commit()
    db.refresh(tank)
    return _serialize(tank)


@router.get("/{tank_id:int}/history")
def tank_history(
    tank_id: int,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    tank = db.get(WaterTank, tank_id)
    if tank is None:
        raise HTTPException(status_code=404, detail="Tank not found")
    readings = list(
        db.scalars(
            select(SensorReading)
            .where(
                SensorReading.zone_id == tank.zone_id,
                SensorReading.tank_level_pct.is_not(None),
            )
            .order_by(SensorReading.recorded_at.desc())
            .limit(limit)
        ).all()
    )
    return [
        {
            "recorded_at": reading.recorded_at,
            "level_pct": reading.tank_level_pct,
            "source": reading.source,
        }
        for reading in readings
    ]
