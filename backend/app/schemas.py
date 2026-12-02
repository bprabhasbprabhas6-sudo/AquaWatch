"""Pydantic request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Authentication and users
# ---------------------------------------------------------------------------
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserOut"


class PasswordResetRequest(BaseModel):
    email: str


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=200)


class ProfileUpdate(BaseModel):
    full_name: str | None = None
    email: str | None = None
    username: str | None = None


class RoleOut(ORMModel):
    id: int
    name: str
    description: str | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    email: str = Field(min_length=5, max_length=160)
    full_name: str | None = None
    password: str = Field(min_length=8, max_length=200)
    role_id: int
    is_active: bool = True


class UserUpdate(BaseModel):
    email: str | None = None
    full_name: str | None = None
    role_id: int | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)


class UserOut(ORMModel):
    id: int
    username: str
    email: str
    full_name: str | None = None
    role_id: int
    role_name: str | None = None
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None = None


# ---------------------------------------------------------------------------
# Network assets
# ---------------------------------------------------------------------------
class ZoneCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=40)
    description: str | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class ZoneUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class ZoneOut(ORMModel):
    id: int
    name: str
    code: str
    description: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    created_at: datetime


class PipelineCreate(BaseModel):
    zone_id: int
    code: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    diameter_mm: float | None = Field(default=None, gt=0)
    length_m: float | None = Field(default=None, gt=0)
    material: str | None = None
    status: str = "active"


class PipelineUpdate(BaseModel):
    name: str | None = None
    diameter_mm: float | None = Field(default=None, gt=0)
    length_m: float | None = Field(default=None, gt=0)
    material: str | None = None
    status: str | None = None


class PipelineOut(ORMModel):
    id: int
    zone_id: int
    code: str
    name: str
    diameter_mm: float | None = None
    length_m: float | None = None
    material: str | None = None
    status: str
    installed_at: datetime | None = None
    created_at: datetime
    zone_name: str | None = None
    latest_flow_in: float | None = None
    latest_flow_out: float | None = None
    latest_pressure: float | None = None


class SensorCreate(BaseModel):
    code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    sensor_type: str = Field(min_length=2, max_length=40)
    unit: str | None = None
    zone_id: int
    pipeline_id: int | None = None
    status: str = "active"
    latitude: float | None = None
    longitude: float | None = None


class SensorUpdate(BaseModel):
    name: str | None = None
    status: str | None = None
    unit: str | None = None
    pipeline_id: int | None = None


class SensorOut(ORMModel):
    id: int
    code: str
    name: str
    sensor_type: str
    unit: str | None = None
    zone_id: int
    pipeline_id: int | None = None
    status: str
    last_seen_at: datetime | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# Sensor readings
# ---------------------------------------------------------------------------
class ReadingCreate(BaseModel):
    sensor_id: int | None = None
    sensor_code: str | None = None
    pipeline_id: int | None = None
    zone_id: int | None = None
    recorded_at: datetime | None = None
    flow_in_lpm: float | None = Field(default=None, ge=0)
    flow_out_lpm: float | None = Field(default=None, ge=0)
    pressure_bar: float | None = Field(default=None, ge=0)
    tank_level_pct: float | None = Field(default=None, ge=0, le=100)
    volume_in_liters: float | None = Field(default=None, ge=0)
    volume_out_liters: float | None = Field(default=None, ge=0)
    source: str = "live"
    notes: str | None = None

    @model_validator(mode="after")
    def validate_payload(self) -> "ReadingCreate":
        metrics = [
            self.flow_in_lpm,
            self.flow_out_lpm,
            self.pressure_bar,
            self.tank_level_pct,
            self.volume_in_liters,
            self.volume_out_liters,
        ]
        if not any(value is not None for value in metrics):
            raise ValueError("At least one sensor metric must be provided")
        if not any([self.sensor_id, self.sensor_code, self.pipeline_id, self.zone_id]):
            raise ValueError("Provide sensor_id, sensor_code, pipeline_id or zone_id")
        if self.source not in {"live", "simulation", "manual"}:
            raise ValueError("source must be one of: live, simulation, manual")
        return self


class BulkReadingsCreate(BaseModel):
    readings: list[ReadingCreate] = Field(min_length=1, max_length=1000)


class ReadingOut(ORMModel):
    id: int
    sensor_id: int | None = None
    pipeline_id: int | None = None
    zone_id: int
    recorded_at: datetime
    flow_in_lpm: float | None = None
    flow_out_lpm: float | None = None
    pressure_bar: float | None = None
    tank_level_pct: float | None = None
    volume_in_liters: float | None = None
    volume_out_liters: float | None = None
    source: str
    is_valid: bool
    quality_flag: str
    notes: str | None = None


# ---------------------------------------------------------------------------
# Detection, alerts and maintenance
# ---------------------------------------------------------------------------
class LeakageAnalyzeRequest(BaseModel):
    pipeline_id: int | None = None
    zone_id: int | None = None
    minutes: int | None = Field(default=None, ge=5, le=10080)
    dry_run: bool = False


class LeakageEventOut(ORMModel):
    id: int
    pipeline_id: int
    zone_id: int
    detected_at: datetime
    loss_liters: float
    loss_percent: float
    severity: str
    confidence: float
    status: str
    method: str
    explanation: dict[str, Any] | None = None
    reading_ids: list[int] | None = None


class AlertUpdate(BaseModel):
    status: str = Field(pattern="^(open|acknowledged|resolved)$")


class MaintenanceCreate(BaseModel):
    pipeline_id: int
    alert_id: int | None = None
    title: str = Field(min_length=3, max_length=180)
    description: str | None = None
    priority: str = "medium"
    status: str = "scheduled"
    assigned_to: str | None = None
    scheduled_at: datetime | None = None
    notes: str | None = None


class MaintenanceUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    priority: str | None = None
    status: str | None = None
    assigned_to: str | None = None
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    notes: str | None = None
    resolution_summary: str | None = None


class MaintenanceOut(ORMModel):
    id: int
    pipeline_id: int
    alert_id: int | None = None
    title: str
    description: str | None = None
    priority: str
    status: str
    assigned_to: str | None = None
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    notes: str | None = None
    resolution_summary: str | None = None
    created_at: datetime
    updated_at: datetime


class TankCreate(BaseModel):
    zone_id: int
    code: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    capacity_liters: float = Field(gt=0)
    current_level_pct: float = Field(default=0, ge=0, le=100)


class TankUpdate(BaseModel):
    name: str | None = None
    capacity_liters: float | None = Field(default=None, gt=0)
    current_level_pct: float | None = Field(default=None, ge=0, le=100)
    status: str | None = None


class TankOut(ORMModel):
    id: int
    zone_id: int
    code: str
    name: str
    capacity_liters: float
    current_level_pct: float
    status: str
    updated_at: datetime


class SimulationRequest(BaseModel):
    hours: int = Field(default=24, ge=1, le=720)
    interval_minutes: int = Field(default=60, ge=1, le=1440)
    anomaly_rate: float = Field(default=0.08, ge=0, le=1)
    tick: bool = False


TokenResponse.model_rebuild()
