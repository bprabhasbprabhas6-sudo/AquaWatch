"""Dashboard and analytics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import User
from ..services.analytics import (
    consumption_analytics,
    get_dashboard_kpis,
    maintenance_priorities,
    network_map,
    pressure_analytics,
    recent_activity,
    water_loss_analytics,
)
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)


@router.get("/dashboard")
def dashboard_kpis(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return get_dashboard_kpis(db)


@router.get("/consumption")
def consumption(
    group_by: str = Query("day", pattern="^(day|week|month)$"),
    days: int = Query(30, ge=1, le=730),
    zone_id: int | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return consumption_analytics(db, group_by=group_by, days=days, zone_id=zone_id)


@router.get("/water-loss")
def water_loss(
    days: int = Query(30, ge=1, le=730),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return water_loss_analytics(db, days=days)


@router.get("/pressure")
def pressure(
    hours: int = Query(72, ge=1, le=8760),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return pressure_analytics(db, hours=hours)


@router.get("/maintenance-priorities")
def priorities(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return maintenance_priorities(db)


@router.get("/network-map")
def network(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return network_map(db)


@router.get("/recent-activity")
def activity(
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return recent_activity(db, limit=limit)
