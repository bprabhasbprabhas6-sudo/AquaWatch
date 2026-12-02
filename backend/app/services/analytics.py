"""Analytics services deriving every metric from persisted database records."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Alert,
    Anomaly,
    ConsumptionRecord,
    LeakageEvent,
    MaintenanceRecord,
    Pipeline,
    Sensor,
    SensorReading,
    SystemLog,
    WaterTank,
    Zone,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _safe(value: float | None) -> float:
    return float(value or 0.0)


def get_dashboard_kpis(db: Session) -> dict[str, Any]:
    readings = list(
        db.scalars(
            select(SensorReading).where(SensorReading.is_valid.is_(True))
        ).all()
    )
    total_in = sum(_safe(r.volume_in_liters) for r in readings)
    total_out = sum(_safe(r.volume_out_liters) for r in readings)
    if total_in == 0:
        total_in = sum(
            _safe(r.flow_in_lpm) * 60 for r in readings if r.flow_in_lpm is not None
        )
        total_out = sum(
            _safe(r.flow_out_lpm) * 60 for r in readings if r.flow_out_lpm is not None
        )
    estimated_loss = max(0.0, total_in - total_out)
    efficiency = (total_out / total_in * 100) if total_in > 0 else 0.0

    active_leakage_alerts = len(
        list(
            db.scalars(
                select(Alert).where(
                    Alert.event_type == "leakage",
                    Alert.status.in_(["open", "acknowledged"]),
                )
            ).all()
        )
    )
    total_pipelines = len(list(db.scalars(select(Pipeline)).all()))
    active_pipelines = len(
        list(db.scalars(select(Pipeline).where(Pipeline.status == "active")).all())
    )
    active_sensors = len(list(db.scalars(select(Sensor).where(Sensor.status == "active")).all()))
    tanks = list(db.scalars(select(WaterTank)).all())
    tank_levels = [
        {
            "id": tank.id,
            "name": tank.name,
            "code": tank.code,
            "level_pct": round(tank.current_level_pct, 1),
            "status": tank.status,
        }
        for tank in tanks
    ]
    avg_tank = sum(t.current_level_pct for t in tanks) / len(tanks) if tanks else 0.0

    sources = {r.source for r in readings}
    if "simulation" in sources and sources - {"simulation"}:
        data_mode = "Mixed Mode"
    elif "simulation" in sources:
        data_mode = "Simulation Mode"
    elif sources:
        data_mode = "Live Monitoring Mode"
    else:
        data_mode = "No Data"

    latest_reading = max((r.recorded_at for r in readings), default=None)

    return {
        "total_distributed_liters": round(total_in, 2),
        "total_consumed_liters": round(total_out, 2),
        "estimated_loss_liters": round(estimated_loss, 2),
        "distribution_efficiency_pct": round(efficiency, 2),
        "active_leakage_alerts": active_leakage_alerts,
        "total_pipelines": total_pipelines,
        "active_pipelines": active_pipelines,
        "active_sensors": active_sensors,
        "average_tank_level_pct": round(avg_tank, 1),
        "tank_levels": tank_levels,
        "data_mode": data_mode,
        "latest_reading_at": latest_reading.isoformat() if latest_reading else None,
    }


def consumption_analytics(
    db: Session,
    *,
    group_by: str = "day",
    days: int = 30,
    zone_id: int | None = None,
) -> dict[str, Any]:
    if group_by not in {"day", "week", "month"}:
        group_by = "day"

    stmt = select(ConsumptionRecord, Zone.name).join(Zone, Zone.id == ConsumptionRecord.zone_id)
    stmt = stmt.where(ConsumptionRecord.recorded_at >= utcnow() - timedelta(days=days))
    if zone_id is not None:
        stmt = stmt.where(ConsumptionRecord.zone_id == zone_id)
    rows = db.execute(stmt.order_by(ConsumptionRecord.recorded_at.asc())).all()

    if not rows:
        return {"group_by": group_by, "labels": [], "series": [], "totals": []}

    df = pd.DataFrame(
        [
            {
                "period": record.recorded_at,
                "zone": zone_name,
                "liters": record.consumed_liters,
            }
            for record, zone_name in rows
        ]
    )
    freq = {"day": "D", "week": "W", "month": "M"}[group_by]
    df["label"] = df["period"].dt.to_period(freq).astype(str)

    labels = sorted(df["label"].unique().tolist())
    zones = sorted(df["zone"].unique().tolist())
    series = []
    for zone in zones:
        zone_df = df[df["zone"] == zone].groupby("label")["liters"].sum()
        series.append(
            {
                "name": zone,
                "values": [round(float(zone_df.get(label, 0.0)), 2) for label in labels],
            }
        )
    totals = [
        round(float(df[df["label"] == label]["liters"].sum()), 2) for label in labels
    ]
    return {"group_by": group_by, "labels": labels, "series": series, "totals": totals}


def water_loss_analytics(db: Session, *, days: int = 30) -> dict[str, Any]:
    cutoff = utcnow() - timedelta(days=days)
    rows = db.execute(
        select(SensorReading, Pipeline.code, Zone.name)
        .join(Pipeline, Pipeline.id == SensorReading.pipeline_id)
        .join(Zone, Zone.id == SensorReading.zone_id)
        .where(
            SensorReading.is_valid.is_(True),
            SensorReading.recorded_at >= cutoff,
            SensorReading.pipeline_id.is_not(None),
        )
        .order_by(SensorReading.recorded_at.asc())
    ).all()

    if not rows:
        return {"by_pipeline": [], "daily": [], "summary": {}}

    df = pd.DataFrame(
        [
            {
                "date": reading.recorded_at.date().isoformat(),
                "pipeline": code,
                "zone": zone_name,
                "input": _safe(reading.volume_in_liters)
                or _safe(reading.flow_in_lpm) * 60,
                "output": _safe(reading.volume_out_liters)
                or _safe(reading.flow_out_lpm) * 60,
            }
            for reading, code, zone_name in rows
        ]
    )
    df["loss"] = (df["input"] - df["output"]).clip(lower=0)
    df["loss_pct"] = (df["loss"] / df["input"].replace(0, pd.NA) * 100).fillna(0)

    pipeline_group = df.groupby(["pipeline", "zone"], as_index=False).agg(
        input_liters=("input", "sum"),
        output_liters=("output", "sum"),
        loss_liters=("loss", "sum"),
    )
    pipeline_group["loss_percent"] = (
        pipeline_group["loss_liters"] / pipeline_group["input_liters"].replace(0, pd.NA) * 100
    ).fillna(0)
    pipeline_group = pipeline_group.sort_values("loss_percent", ascending=False)

    daily_group = df.groupby("date", as_index=False).agg(
        input_liters=("input", "sum"),
        output_liters=("output", "sum"),
        loss_liters=("loss", "sum"),
    )
    daily_group["loss_percent"] = (
        daily_group["loss_liters"] / daily_group["input_liters"].replace(0, pd.NA) * 100
    ).fillna(0)

    total_input = float(df["input"].sum())
    total_output = float(df["output"].sum())
    return {
        "by_pipeline": [
            {
                "pipeline": row["pipeline"],
                "zone": row["zone"],
                "input_liters": round(float(row["input_liters"]), 2),
                "output_liters": round(float(row["output_liters"]), 2),
                "loss_liters": round(float(row["loss_liters"]), 2),
                "loss_percent": round(float(row["loss_percent"]), 2),
            }
            for _, row in pipeline_group.iterrows()
        ],
        "daily": [
            {
                "date": row["date"],
                "loss_liters": round(float(row["loss_liters"]), 2),
                "loss_percent": round(float(row["loss_percent"]), 2),
            }
            for _, row in daily_group.iterrows()
        ],
        "summary": {
            "input_liters": round(total_input, 2),
            "output_liters": round(total_output, 2),
            "loss_liters": round(max(0.0, total_input - total_output), 2),
            "loss_percent": round(
                (max(0.0, total_input - total_output) / total_input * 100) if total_input else 0.0,
                2,
            ),
        },
    }


def pressure_analytics(db: Session, *, hours: int = 72) -> dict[str, Any]:
    cutoff = utcnow() - timedelta(hours=hours)
    rows = db.execute(
        select(SensorReading, Pipeline.code, Zone.name)
        .join(Pipeline, Pipeline.id == SensorReading.pipeline_id)
        .join(Zone, Zone.id == SensorReading.zone_id)
        .where(
            SensorReading.pressure_bar.is_not(None),
            SensorReading.recorded_at >= cutoff,
            SensorReading.is_valid.is_(True),
        )
        .order_by(SensorReading.recorded_at.asc())
    ).all()

    if not rows:
        return {"labels": [], "series": [], "latest": []}

    df = pd.DataFrame(
        [
            {
                "time": reading.recorded_at,
                "label": reading.recorded_at.strftime("%m-%d %H:%M"),
                "pipeline": code,
                "zone": zone_name,
                "pressure": reading.pressure_bar,
            }
            for reading, code, zone_name in rows
        ]
    )
    labels = sorted(df["label"].unique().tolist())
    series = []
    for pipeline in sorted(df["pipeline"].unique().tolist()):
        grouped = df[df["pipeline"] == pipeline].groupby("label")["pressure"].mean()
        series.append(
            {
                "name": pipeline,
                "values": [round(float(grouped.get(label, 0.0)), 2) for label in labels],
            }
        )
    latest_rows = (
        df.sort_values("time").groupby("pipeline", as_index=False).last()
    )
    latest = [
        {
            "pipeline": row["pipeline"],
            "zone": row["zone"],
            "pressure_bar": round(float(row["pressure"]), 2),
        }
        for _, row in latest_rows.iterrows()
    ]
    return {"labels": labels, "series": series, "latest": latest}


def maintenance_priorities(db: Session) -> list[dict[str, Any]]:
    pipelines = list(db.scalars(select(Pipeline)).all())
    if not pipelines:
        return []

    cutoff = utcnow() - timedelta(days=7)
    anomalies = list(
        db.scalars(select(Anomaly).where(Anomaly.is_anomaly.is_(True))).all()
    )
    leaks = list(db.scalars(select(LeakageEvent)).all())
    alerts = list(
        db.scalars(select(Alert).where(Alert.status.in_(["open", "acknowledged"]))).all()
    )
    readings = list(
        db.scalars(
            select(SensorReading).where(
                SensorReading.recorded_at >= cutoff,
                SensorReading.is_valid.is_(True),
            )
        ).all()
    )
    repairs = list(db.scalars(select(MaintenanceRecord)).all())

    results: list[dict[str, Any]] = []
    for pipeline in pipelines:
        p_anomalies = [a for a in anomalies if a.pipeline_id == pipeline.id]
        p_leaks = [event for event in leaks if event.pipeline_id == pipeline.id]
        p_alerts = [alert for alert in alerts if alert.pipeline_id == pipeline.id]
        p_readings = [r for r in readings if r.pipeline_id == pipeline.id]
        pressures = [float(r.pressure_bar) for r in p_readings if r.pressure_bar is not None]
        pressure_variance = pd.Series(pressures).var() if len(pressures) > 1 else 0.0
        pressure_variance = 0.0 if pd.isna(pressure_variance) else float(pressure_variance)
        max_loss = max((event.loss_percent for event in p_leaks), default=0.0)
        last_event = max((event.detected_at for event in p_leaks), default=None)
        days_since = (utcnow() - last_event).days if last_event else 30
        completed_repairs = len(
            [r for r in repairs if r.pipeline_id == pipeline.id and r.status == "completed"]
        )

        score = (
            len(p_anomalies) * 4
            + len(p_leaks) * 10
            + max_loss * 0.8
            + pressure_variance * 15
            + len(p_alerts) * 8
            + max(0, 14 - days_since) * 0.5
        )
        score = min(100.0, score)
        priority = (
            "critical" if score >= 75 else "high" if score >= 50 else "medium" if score >= 25 else "low"
        )
        reasons: list[str] = []
        if p_leaks:
            reasons.append(f"{len(p_leaks)} leakage event(s), peak loss {max_loss:.1f}%")
        if p_anomalies:
            reasons.append(f"{len(p_anomalies)} anomaly flag(s)")
        if pressure_variance > 0.25:
            reasons.append(f"pressure variance {pressure_variance:.2f} bar²")
        if p_alerts:
            reasons.append(f"{len(p_alerts)} open alert(s)")
        if not reasons:
            reasons.append("No significant recent issues detected")

        results.append(
            {
                "pipeline_id": pipeline.id,
                "pipeline_code": pipeline.code,
                "pipeline_name": pipeline.name,
                "zone": pipeline.zone.name if pipeline.zone else None,
                "priority": priority,
                "score": round(score, 1),
                "reasons": reasons,
                "leakage_events": len(p_leaks),
                "anomalies": len(p_anomalies),
                "completed_repairs": completed_repairs,
            }
        )

    return sorted(results, key=lambda item: item["score"], reverse=True)


def network_map(db: Session) -> dict[str, Any]:
    zones = list(db.scalars(select(Zone)).all())
    pipelines = list(db.scalars(select(Pipeline)).all())
    tanks = list(db.scalars(select(WaterTank)).all())
    latest_by_pipeline: dict[int, SensorReading] = {}
    for reading in db.scalars(
        select(SensorReading)
        .where(SensorReading.pipeline_id.is_not(None))
        .order_by(SensorReading.recorded_at.desc())
    ).all():
        if reading.pipeline_id and reading.pipeline_id not in latest_by_pipeline:
            latest_by_pipeline[reading.pipeline_id] = reading

    return {
        "zones": [
            {
                "id": zone.id,
                "name": zone.name,
                "code": zone.code,
                "latitude": zone.latitude,
                "longitude": zone.longitude,
            }
            for zone in zones
        ],
        "pipelines": [
            {
                "id": pipeline.id,
                "code": pipeline.code,
                "name": pipeline.name,
                "zone_id": pipeline.zone_id,
                "status": pipeline.status,
                "latest_flow_in": (
                    latest_by_pipeline[pipeline.id].flow_in_lpm
                    if pipeline.id in latest_by_pipeline
                    else None
                ),
                "latest_pressure": (
                    latest_by_pipeline[pipeline.id].pressure_bar
                    if pipeline.id in latest_by_pipeline
                    else None
                ),
            }
            for pipeline in pipelines
        ],
        "tanks": [
            {
                "id": tank.id,
                "zone_id": tank.zone_id,
                "name": tank.name,
                "level_pct": tank.current_level_pct,
                "status": tank.status,
            }
            for tank in tanks
        ],
    }


def recent_activity(db: Session, *, limit: int = 10) -> list[dict[str, Any]]:
    logs = list(
        db.scalars(select(SystemLog).order_by(SystemLog.created_at.desc()).limit(limit)).all()
    )
    alerts = list(
        db.scalars(select(Alert).order_by(Alert.created_at.desc()).limit(limit)).all()
    )
    items = [
        {
            "type": "log",
            "timestamp": log.created_at.isoformat(),
            "label": log.message,
            "level": log.level,
        }
        for log in logs
    ]
    items.extend(
        {
            "type": "alert",
            "timestamp": alert.created_at.isoformat(),
            "label": alert.title,
            "level": alert.severity,
        }
        for alert in alerts
    )
    return sorted(items, key=lambda item: item["timestamp"], reverse=True)[:limit]
