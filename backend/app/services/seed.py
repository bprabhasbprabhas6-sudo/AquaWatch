"""Idempotent database seeding for demonstrations and tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MaintenanceRecord,
    Pipeline,
    Role,
    Sensor,
    SensorReading,
    User,
    WaterTank,
    Zone,
)
from ..utils.security import hash_password
from .log_service import log_event
from .simulation import generate_readings


ROLE_NAMES = [
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
]

USERS = [
    ("admin", "admin@aquawatch.local", "AquaWatch Administrator", "Super Admin", "Admin@123"),
    ("water_admin", "water.admin@aquawatch.local", "Water Department Admin", "Water Department Admin", "Water@123"),
    ("zone_manager", "zone.manager@aquawatch.local", "North Zone Manager", "Zone Manager", "Zone@123"),
    ("maintenance", "maintenance@aquawatch.local", "Maintenance Coordinator", "Maintenance Team", "Maintain@123"),
    ("analyst", "analyst@aquawatch.local", "Data Analyst", "Analyst", "Analyst@123"),
    ("viewer", "viewer@aquawatch.local", "General User", "General User", "Viewer@123"),
]

ZONES = [
    ("North Residential Zone", "Z-A", 28.6200, 77.2150, "Residential distribution network"),
    ("Central Distribution Zone", "Z-B", 28.6139, 77.2090, "Mixed residential and commercial network"),
    ("Industrial Corridor Zone", "Z-C", 28.5900, 77.2500, "Industrial supply network"),
]

PIPELINES = [
    ("Z-A", "A-101", "North Main Line", 250, 1800, "HDPE"),
    ("Z-A", "A-102", "North Branch Line", 180, 1200, "PVC"),
    ("Z-B", "B-102", "Central Trunk Main", 300, 2400, "CI"),
    ("Z-B", "B-103", "Central Feeder Line", 200, 1500, "HDPE"),
    ("Z-C", "C-101", "Industrial Supply Main", 350, 3200, "MS"),
]


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _get_zone(db: Session, code: str) -> Zone:
    zone = db.scalar(select(Zone).where(Zone.code == code))
    if zone is None:
        raise RuntimeError(f"Seed zone {code} is missing")
    return zone


def _ensure_role(db: Session, name: str, description: str | None = None) -> Role:
    role = db.scalar(select(Role).where(Role.name == name))
    if role is None:
        role = Role(name=name, description=description or f"{name} permissions")
        db.add(role)
        db.flush()
    return role


def _ensure_user(
    db: Session,
    username: str,
    email: str,
    full_name: str,
    role: Role,
    password: str,
) -> User:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(
            username=username,
            email=email,
            full_name=full_name,
            hashed_password=hash_password(password),
            role_id=role.id,
            is_active=True,
        )
        db.add(user)
        db.flush()
    return user


def seed_database(db: Session) -> None:
    """Populate roles, demo accounts, zones, pipelines, sensors and sample history."""
    for name in ROLE_NAMES:
        _ensure_role(db, name)

    roles = {role.name: role for role in db.scalars(select(Role)).all()}
    for username, email, full_name, role_name, password in USERS:
        _ensure_user(db, username, email, full_name, roles[role_name], password)

    for name, code, lat, lon, description in ZONES:
        zone = db.scalar(select(Zone).where(Zone.code == code))
        if zone is None:
            zone = Zone(
                name=name,
                code=code,
                description=description,
                latitude=lat,
                longitude=lon,
            )
            db.add(zone)
            db.flush()

        tank = db.scalar(select(WaterTank).where(WaterTank.code == f"TK-{code}"))
        if tank is None:
            db.add(
                WaterTank(
                    zone_id=zone.id,
                    code=f"TK-{code}",
                    name=f"{name} Storage Tank",
                    capacity_liters=500000,
                    current_level_pct=62.0,
                    status="normal",
                )
            )

        level_code = f"LT-{code}"
        if not db.scalar(select(Sensor).where(Sensor.code == level_code)):
            db.add(
                Sensor(
                    code=level_code,
                    name=f"{zone.name} Tank Level Sensor",
                    sensor_type="level",
                    unit="%",
                    zone_id=zone.id,
                    status="active",
                )
            )

    for zone_code, code, name, diameter, length, material in PIPELINES:
        zone = _get_zone(db, zone_code)
        pipeline = db.scalar(select(Pipeline).where(Pipeline.code == code))
        if pipeline is None:
            pipeline = Pipeline(
                zone_id=zone.id,
                code=code,
                name=name,
                diameter_mm=diameter,
                length_m=length,
                material=material,
                status="active",
                installed_at=_utcnow() - timedelta(days=900),
            )
            db.add(pipeline)
            db.flush()

        sensor_specs = [
            (f"FI-{code}", f"{code} Inlet Flow", "flow_in", "L/min"),
            (f"FO-{code}", f"{code} Outlet Flow", "flow_out", "L/min"),
            (f"PT-{code}", f"{code} Pressure Transmitter", "pressure", "bar"),
        ]
        for sensor_code, sensor_name, sensor_type, unit in sensor_specs:
            if not db.scalar(select(Sensor).where(Sensor.code == sensor_code)):
                db.add(
                    Sensor(
                        code=sensor_code,
                        name=sensor_name,
                        sensor_type=sensor_type,
                        unit=unit,
                        zone_id=zone.id,
                        pipeline_id=pipeline.id,
                        status="active",
                    )
                )

    db.flush()

    if not db.scalar(select(SensorReading.id).limit(1)):
        generate_readings(
            db,
            hours=24 * 7,
            interval_minutes=60,
            anomaly_rate=0.06,
            commit=False,
        )
        from .detection import analyze_all_pipelines

        analyze_all_pipelines(db, minutes=24 * 60, commit=False)

        from ..models import LeakageEvent

        leakage = db.scalar(select(LeakageEvent).order_by(LeakageEvent.detected_at.desc()))
        if leakage is not None:
            db.add(
                MaintenanceRecord(
                    pipeline_id=leakage.pipeline_id,
                    title="Inspect suspected leakage section",
                    description=(
                        "Follow up on the automatically generated leakage alert. "
                        "Verify inlet/outlet meters and inspect joints and valves."
                    ),
                    priority="high" if leakage.severity in {"high", "critical"} else "medium",
                    status="scheduled",
                    assigned_to="Maintenance Team",
                    scheduled_at=_utcnow() + timedelta(days=1),
                )
            )

    log_event(
        db,
        "AquaWatch database initialized with simulation-mode sample data",
        module="seed",
    )
    db.commit()
