"""Water distribution zone endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import User, Zone
from ..schemas import ZoneCreate, ZoneOut, ZoneUpdate
from ..services.log_service import log_event
from ..utils.dependencies import require_roles
from .helpers import serialize_pipeline

router = APIRouter(prefix="/api/zones", tags=["Zones"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
WRITER_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager")


@router.get("", response_model=list[ZoneOut])
def list_zones(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return list(db.scalars(select(Zone).order_by(Zone.id).offset(skip).limit(limit)).all())


@router.post("", response_model=ZoneOut, status_code=status.HTTP_201_CREATED)
def create_zone(
    payload: ZoneCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Super Admin", "Water Department Admin")),
):
    if db.scalar(select(Zone).where(Zone.code == payload.code)):
        raise HTTPException(status_code=409, detail="Zone code already exists")
    zone = Zone(**payload.model_dump())
    db.add(zone)
    log_event(db, f"Zone {zone.name} created", module="zones", user_id=current_user.id)
    db.commit()
    db.refresh(zone)
    return zone


@router.get("/{zone_id}", response_model=ZoneOut)
def get_zone(
    zone_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    return zone


@router.get("/{zone_id}/pipelines")
def zone_pipelines(
    zone_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    return [serialize_pipeline(db, pipeline) for pipeline in zone.pipelines]


@router.patch("/{zone_id}", response_model=ZoneOut)
def update_zone(
    zone_id: int,
    payload: ZoneUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(zone, field, value)
    log_event(db, f"Zone {zone.name} updated", module="zones", user_id=current_user.id)
    db.commit()
    db.refresh(zone)
    return zone


@router.delete("/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_zone(
    zone_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Super Admin")),
):
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    name = zone.name
    db.delete(zone)
    log_event(db, f"Zone {name} deleted", module="zones", user_id=current_user.id)
    db.commit()
    return None
