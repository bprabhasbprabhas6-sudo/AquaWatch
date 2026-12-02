"""SQLAlchemy models for the AquaWatch domain."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from ..database.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(80), unique=True, nullable=False, index=True)
    description = Column(String(255), nullable=True)
    users = relationship("User", back_populates="role")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(80), unique=True, nullable=False, index=True)
    email = Column(String(160), unique=True, nullable=False, index=True)
    full_name = Column(String(160), nullable=True)
    hashed_password = Column(String(255), nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    last_login_at = Column(DateTime, nullable=True)
    reset_token = Column(String(255), nullable=True)
    reset_token_expires_at = Column(DateTime, nullable=True)

    role = relationship("Role", back_populates="users")


class Zone(Base):
    __tablename__ = "zones"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False, index=True)
    code = Column(String(40), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    pipelines = relationship("Pipeline", back_populates="zone", cascade="all, delete-orphan")
    sensors = relationship("Sensor", back_populates="zone", cascade="all, delete-orphan")
    tanks = relationship("WaterTank", back_populates="zone", cascade="all, delete-orphan")


class Pipeline(Base):
    __tablename__ = "pipelines"

    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=False, index=True)
    code = Column(String(60), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    diameter_mm = Column(Float, nullable=True)
    length_m = Column(Float, nullable=True)
    material = Column(String(80), nullable=True)
    status = Column(String(40), default="active", nullable=False, index=True)
    installed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    zone = relationship("Zone", back_populates="pipelines")
    sensors = relationship("Sensor", back_populates="pipeline", cascade="all, delete-orphan")
    readings = relationship("SensorReading", back_populates="pipeline", cascade="all, delete-orphan")


class Sensor(Base):
    __tablename__ = "sensors"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(80), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    sensor_type = Column(String(40), nullable=False, index=True)  # flow_in, flow_out, pressure, level
    unit = Column(String(30), nullable=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=False, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=True, index=True)
    status = Column(String(40), default="active", nullable=False, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    last_seen_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    zone = relationship("Zone", back_populates="sensors")
    pipeline = relationship("Pipeline", back_populates="sensors")
    readings = relationship("SensorReading", back_populates="sensor", cascade="all, delete-orphan")


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        Index("ix_readings_pipeline_recorded", "pipeline_id", "recorded_at"),
        Index("ix_readings_zone_recorded", "zone_id", "recorded_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(Integer, ForeignKey("sensors.id"), nullable=True, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=True, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=False, index=True)
    recorded_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    flow_in_lpm = Column(Float, nullable=True)
    flow_out_lpm = Column(Float, nullable=True)
    pressure_bar = Column(Float, nullable=True)
    tank_level_pct = Column(Float, nullable=True)
    volume_in_liters = Column(Float, nullable=True)
    volume_out_liters = Column(Float, nullable=True)
    source = Column(String(30), default="live", nullable=False, index=True)  # simulation | live | manual
    is_valid = Column(Boolean, default=True, nullable=False)
    quality_flag = Column(String(40), default="ok", nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    sensor = relationship("Sensor", back_populates="readings")
    pipeline = relationship("Pipeline", back_populates="readings")
    zone = relationship("Zone")


class WaterTank(Base):
    __tablename__ = "water_tanks"

    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=False, index=True)
    code = Column(String(60), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    capacity_liters = Column(Float, nullable=False)
    current_level_pct = Column(Float, nullable=False, default=0)
    status = Column(String(40), default="normal", nullable=False, index=True)
    updated_at = Column(DateTime, default=utcnow, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    zone = relationship("Zone", back_populates="tanks")


class LeakageEvent(Base):
    __tablename__ = "leakage_events"

    id = Column(Integer, primary_key=True, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=False, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=False, index=True)
    detected_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    loss_liters = Column(Float, nullable=False)
    loss_percent = Column(Float, nullable=False)
    severity = Column(String(30), nullable=False, index=True)
    confidence = Column(Float, nullable=False)
    status = Column(String(40), default="open", nullable=False, index=True)
    method = Column(String(80), nullable=False)
    explanation = Column(JSON, nullable=True)
    reading_ids = Column(JSON, nullable=True)

    pipeline = relationship("Pipeline")
    zone = relationship("Zone")


class Anomaly(Base):
    __tablename__ = "anomalies"

    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(Integer, ForeignKey("sensors.id"), nullable=True, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=True, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=True, index=True)
    reading_id = Column(Integer, ForeignKey("sensor_readings.id"), nullable=True, index=True)
    detected_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    anomaly_type = Column(String(60), nullable=False, index=True)
    score = Column(Float, nullable=False)
    is_anomaly = Column(Boolean, default=False, nullable=False, index=True)
    model = Column(String(80), nullable=False)
    details = Column(JSON, nullable=True)

    reading = relationship("SensorReading")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=True, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=True, index=True)
    leakage_event_id = Column(Integer, ForeignKey("leakage_events.id"), nullable=True, index=True)
    event_type = Column(String(60), nullable=False, index=True)
    severity = Column(String(30), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    message = Column(Text, nullable=False)
    status = Column(String(30), default="open", nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    acknowledged_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    acknowledged_at = Column(DateTime, nullable=True)
    resolved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    meta = Column("metadata", JSON, nullable=True)

    zone = relationship("Zone")
    pipeline = relationship("Pipeline")
    leakage_event = relationship("LeakageEvent")


class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"

    id = Column(Integer, primary_key=True, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=False, index=True)
    alert_id = Column(Integer, ForeignKey("alerts.id"), nullable=True, index=True)
    title = Column(String(180), nullable=False)
    description = Column(Text, nullable=True)
    priority = Column(String(30), default="medium", nullable=False, index=True)
    status = Column(String(40), default="scheduled", nullable=False, index=True)
    assigned_to = Column(String(120), nullable=True)
    scheduled_at = Column(DateTime, nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    resolution_summary = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    pipeline = relationship("Pipeline")
    alert = relationship("Alert")


class ConsumptionRecord(Base):
    __tablename__ = "consumption_records"
    __table_args__ = (
        UniqueConstraint("zone_id", "recorded_at", "source", name="uq_consumption_zone_time_source"),
    )

    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(Integer, ForeignKey("zones.id"), nullable=False, index=True)
    pipeline_id = Column(Integer, ForeignKey("pipelines.id"), nullable=True, index=True)
    recorded_at = Column(DateTime, nullable=False, index=True)
    consumed_liters = Column(Float, nullable=False)
    source = Column(String(30), default="derived", nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    zone = relationship("Zone")
    pipeline = relationship("Pipeline")


class SystemLog(Base):
    __tablename__ = "system_logs"

    id = Column(Integer, primary_key=True, index=True)
    level = Column(String(20), default="INFO", nullable=False, index=True)
    message = Column(Text, nullable=False)
    module = Column(String(80), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    context = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
