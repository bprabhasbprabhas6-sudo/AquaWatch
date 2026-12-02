"""Pipeline registry endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import Pipeline, User, Zone
from ..schemas import PipelineCreate, PipelineOut, PipelineUpdate
from ..services.log_service import log_event
from ..utils.dependencies import require_roles
from .helpers import serialize_pipeline

router = APIRouter(prefix="/api/pipelines", tags=["Pipelines"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
WRITER_ROLES = ("Super Admin", "Water Department Admin", "Zone Manager")


@router.get("", response_model=list[PipelineOut])
def list_pipelines(
    zone_id: int | None = None,
    pipeline_status: str | None = Query(default=None, alias="status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    stmt = select(Pipeline).order_by(Pipeline.id).offset(skip).limit(limit)
    if zone_id is not None:
        stmt = stmt.where(Pipeline.zone_id == zone_id)
    if pipeline_status:
        stmt = stmt.where(Pipeline.status == pipeline_status)
    return [serialize_pipeline(db, pipeline) for pipeline in db.scalars(stmt).all()]


@router.post("", response_model=PipelineOut, status_code=status.HTTP_201_CREATED)
def create_pipeline(
    payload: PipelineCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    if db.scalar(select(Pipeline).where(Pipeline.code == payload.code)):
        raise HTTPException(status_code=409, detail="Pipeline code already exists")
    if db.get(Zone, payload.zone_id) is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    pipeline = Pipeline(**payload.model_dump())
    db.add(pipeline)
    log_event(
        db,
        f"Pipeline {pipeline.code} registered",
        module="pipelines",
        user_id=current_user.id,
    )
    db.commit()
    db.refresh(pipeline)
    return serialize_pipeline(db, pipeline)


@router.get("/{pipeline_id}", response_model=PipelineOut)
def get_pipeline(
    pipeline_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    pipeline = db.get(Pipeline, pipeline_id)
    if pipeline is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    return serialize_pipeline(db, pipeline)


@router.patch("/{pipeline_id}", response_model=PipelineOut)
def update_pipeline(
    pipeline_id: int,
    payload: PipelineUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*WRITER_ROLES)),
):
    pipeline = db.get(Pipeline, pipeline_id)
    if pipeline is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(pipeline, field, value)
    log_event(
        db,
        f"Pipeline {pipeline.code} updated",
        module="pipelines",
        user_id=current_user.id,
    )
    db.commit()
    db.refresh(pipeline)
    return serialize_pipeline(db, pipeline)


@router.delete("/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pipeline(
    pipeline_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Super Admin")),
):
    pipeline = db.get(Pipeline, pipeline_id)
    if pipeline is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    code = pipeline.code
    db.delete(pipeline)
    log_event(db, f"Pipeline {code} deleted", module="pipelines", user_id=current_user.id)
    db.commit()
    return None
