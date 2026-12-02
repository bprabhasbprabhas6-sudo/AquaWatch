"""Leakage event endpoints and manual analysis trigger."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import LeakageEvent, Pipeline, User, Zone
from ..schemas import LeakageAnalyzeRequest
from ..services.detection import analyze_all_pipelines, analyze_pipeline
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/leakages", tags=["Leakage Detection"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
ANALYST_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager", "Analyst")


def _serialize_event(db: Session, event: LeakageEvent) -> dict:
    pipeline = db.get(Pipeline, event.pipeline_id)
    zone = db.get(Zone, event.zone_id)
    return {
        "id": event.id,
        "pipeline_id": event.pipeline_id,
        "pipeline_code": pipeline.code if pipeline else None,
        "pipeline_name": pipeline.name if pipeline else None,
        "zone_id": event.zone_id,
        "zone_name": zone.name if zone else None,
        "detected_at": event.detected_at,
        "loss_liters": round(event.loss_liters, 2),
        "loss_percent": round(event.loss_percent, 2),
        "severity": event.severity,
        "confidence": round(event.confidence, 3),
        "status": event.status,
        "method": event.method,
        "explanation": event.explanation,
        "reading_ids": event.reading_ids,
    }


@router.get("")
def list_leakages(
    pipeline_id: int | None = None,
    zone_id: int | None = None,
    severity: str | None = None,
    event_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(LeakageEvent).order_by(LeakageEvent.detected_at.desc()).limit(limit)
    if pipeline_id is not None:
        stmt = stmt.where(LeakageEvent.pipeline_id == pipeline_id)
    if zone_id is not None:
        stmt = stmt.where(LeakageEvent.zone_id == zone_id)
    if severity:
        stmt = stmt.where(LeakageEvent.severity == severity)
    if event_status:
        stmt = stmt.where(LeakageEvent.status == event_status)
    return [_serialize_event(db, event) for event in db.scalars(stmt).all()]


@router.post("/analyze")
def analyze(
    payload: LeakageAnalyzeRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*ANALYST_ROLES)),
):
    if payload.pipeline_id is not None:
        pipeline = db.get(Pipeline, payload.pipeline_id)
        if pipeline is None:
            raise HTTPException(status_code=404, detail="Pipeline not found")
        result = analyze_pipeline(
            db,
            pipeline,
            minutes=payload.minutes,
            dry_run=payload.dry_run,
            commit=True,
        )
        return {"results": [result.as_dict()]}

    stmt = select(Pipeline).where(Pipeline.status == "active")
    if payload.zone_id is not None:
        if db.get(Zone, payload.zone_id) is None:
            raise HTTPException(status_code=404, detail="Zone not found")
        stmt = stmt.where(Pipeline.zone_id == payload.zone_id)
    pipelines = list(db.scalars(stmt).all())
    results = analyze_all_pipelines(
        db,
        minutes=payload.minutes,
        dry_run=payload.dry_run,
        commit=True,
    )
    # analyze_all_pipelines intentionally ignores zone for global runs; filter here.
    if payload.zone_id is not None:
        allowed = {pipeline.id for pipeline in pipelines}
        results = [result for result in results if result.pipeline_id in allowed]
    return {"results": [result.as_dict() for result in results]}


@router.get("/{event_id:int}")
def get_leakage(
    event_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    event = db.get(LeakageEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Leakage event not found")
    return _serialize_event(db, event)
