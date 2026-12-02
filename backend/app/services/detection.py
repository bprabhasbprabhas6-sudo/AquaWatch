"""Explainable leakage detection and alert generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..ml.anomaly import anomaly_scores
from ..models import Alert, Anomaly, LeakageEvent, Pipeline, Sensor, SensorReading
from .log_service import log_event


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass
class DetectionResult:
    pipeline_id: int
    zone_id: int | None
    reading_ids: list[int] = field(default_factory=list)
    input_volume_liters: float = 0.0
    output_volume_liters: float = 0.0
    loss_liters: float = 0.0
    loss_percent: float = 0.0
    severity: str | None = None
    confidence: float = 0.0
    method: str = "volume-balance"
    anomaly_score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    location_hint: str | None = None
    is_leak: bool = False
    event_id: int | None = None
    alert_id: int | None = None
    created: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "pipeline_id": self.pipeline_id,
            "zone_id": self.zone_id,
            "readings_analyzed": len(self.reading_ids),
            "input_volume_liters": round(self.input_volume_liters, 2),
            "output_volume_liters": round(self.output_volume_liters, 2),
            "loss_liters": round(self.loss_liters, 2),
            "loss_percent": round(self.loss_percent, 2),
            "severity": self.severity,
            "confidence": round(self.confidence, 3),
            "method": self.method,
            "anomaly_score": round(self.anomaly_score, 3),
            "reasons": self.reasons,
            "location_hint": self.location_hint,
            "is_leak": self.is_leak,
            "event_id": self.event_id,
            "alert_id": self.alert_id,
            "created": self.created,
        }


def classify_severity(loss_percent: float) -> str | None:
    """Map a loss percentage to the PRD severity levels."""
    if loss_percent >= settings.leak_critical_pct:
        return "critical"
    if loss_percent >= settings.leak_high_pct:
        return "high"
    if loss_percent >= settings.leak_medium_pct:
        return "medium"
    if loss_percent >= settings.leak_low_pct:
        return "low"
    return None


def _volumes(reading: SensorReading, minutes: float) -> tuple[float, float]:
    vin = reading.volume_in_liters
    vout = reading.volume_out_liters
    if vin is None and reading.flow_in_lpm is not None:
        vin = reading.flow_in_lpm * minutes
    if vout is None and reading.flow_out_lpm is not None:
        vout = reading.flow_out_lpm * minutes
    return float(vin or 0.0), float(vout or 0.0)


def _confidence(loss_percent: float, sustained: int, pressure_drop: float, anomaly: float) -> float:
    value = 0.52
    value += min(loss_percent / 100.0, 0.30)
    if sustained >= 3:
        value += 0.08
    elif sustained == 2:
        value += 0.04
    if pressure_drop >= 0.5:
        value += 0.07
    value += anomaly * 0.06
    return float(min(0.99, max(0.50, value)))


def _recent_duplicate_exists(db: Session, pipeline_id: int, minutes: int = 30) -> bool:
    cutoff = utcnow() - timedelta(minutes=minutes)
    stmt = select(Alert.id).where(
        Alert.pipeline_id == pipeline_id,
        Alert.event_type == "leakage",
        Alert.status.in_(["open", "acknowledged"]),
        Alert.created_at >= cutoff,
    )
    return db.execute(stmt.limit(1)).first() is not None


def analyze_pipeline(
    db: Session,
    pipeline: Pipeline,
    *,
    minutes: int | None = None,
    dry_run: bool = False,
    commit: bool = True,
    default_interval_minutes: float = 60.0,
) -> DetectionResult:
    """Analyze recent readings for one pipeline and optionally persist findings."""
    window = minutes or settings.leak_analysis_window_minutes
    cutoff = utcnow() - timedelta(minutes=window)
    readings = list(
        db.scalars(
            select(SensorReading)
            .where(
                SensorReading.pipeline_id == pipeline.id,
                SensorReading.is_valid.is_(True),
                SensorReading.recorded_at >= cutoff,
            )
            .order_by(SensorReading.recorded_at.asc())
        ).all()
    )

    result = DetectionResult(pipeline_id=pipeline.id, zone_id=pipeline.zone_id)
    usable = [r for r in readings if r.flow_in_lpm is not None or r.volume_in_liters is not None]
    if not usable:
        result.reasons.append("No valid input-flow readings in the selected window")
        return result

    total_in = 0.0
    total_out = 0.0
    sustained = 0
    pressures: list[float] = []
    previous: SensorReading | None = None

    for reading in usable:
        if previous and previous.recorded_at and reading.recorded_at:
            delta = (reading.recorded_at - previous.recorded_at).total_seconds() / 60
            interval = delta if 0 < delta <= 24 * 60 else default_interval_minutes
        else:
            interval = default_interval_minutes

        vin, vout = _volumes(reading, interval)
        total_in += vin
        total_out += vout
        if vin > 0:
            reading_loss_pct = max(0.0, (vin - vout) / vin * 100)
            if reading_loss_pct >= settings.leak_low_pct:
                sustained += 1
        if reading.pressure_bar is not None:
            pressures.append(float(reading.pressure_bar))
        previous = reading

    result.reading_ids = [r.id for r in usable]
    result.input_volume_liters = total_in
    result.output_volume_liters = min(total_out, total_in)
    result.loss_liters = max(0.0, total_in - total_out)
    result.loss_percent = (result.loss_liters / total_in * 100) if total_in > 0 else 0.0

    scores, method = anomaly_scores(usable, default_interval_minutes)
    result.anomaly_score = max(scores) if scores else 0.0
    result.method = f"volume-balance + {method}"

    if not dry_run and scores:
        existing_anomaly_readings = set(
            db.scalars(
                select(Anomaly.reading_id).where(Anomaly.reading_id.in_(result.reading_ids))
            ).all()
        ) if result.reading_ids else set()
        for reading, score in zip(usable, scores):
            interval = default_interval_minutes
            vin, vout = _volumes(reading, interval)
            reading_loss = ((vin - vout) / vin * 100) if vin > 0 else 0.0
            flagged_by_rule = reading_loss >= settings.leak_low_pct
            if reading.id in existing_anomaly_readings or not (score >= 0.65 or flagged_by_rule):
                continue
            stored_score = score if score >= 0.65 else min(0.99, reading_loss / 100)
            db.add(
                Anomaly(
                    sensor_id=reading.sensor_id,
                    pipeline_id=pipeline.id,
                    zone_id=pipeline.zone_id,
                    reading_id=reading.id,
                    detected_at=utcnow(),
                    anomaly_type="flow_imbalance" if reading_loss >= settings.leak_low_pct else "unusual_pattern",
                    score=float(stored_score),
                    is_anomaly=True,
                    model=method,
                    details={
                        "loss_percent": round(float(reading_loss), 2),
                        "flow_in_lpm": reading.flow_in_lpm,
                        "flow_out_lpm": reading.flow_out_lpm,
                        "pressure_bar": reading.pressure_bar,
                    },
                )
            )

    pressure_drop = max(pressures) - min(pressures) if len(pressures) >= 2 else 0.0
    avg_pressure = sum(pressures) / len(pressures) if pressures else None

    sensors = list(
        db.scalars(select(Sensor).where(Sensor.pipeline_id == pipeline.id)).all()
    )
    sensor_codes = {sensor.sensor_type: sensor.code for sensor in sensors}
    zone_name = pipeline.zone.name if pipeline.zone else f"Zone {pipeline.zone_id}"
    result.location_hint = f"{zone_name} / {pipeline.code}"

    result.reasons.append(
        f"Input-output volume difference is {result.loss_percent:.1f}% "
        f"({result.loss_liters:.0f} L) over {len(usable)} readings"
    )
    if sustained >= 2:
        result.reasons.append(f"Abnormal difference persisted across {sustained} readings")
    if avg_pressure is not None:
        result.reasons.append(f"Average pressure was {avg_pressure:.2f} bar")
    if pressure_drop >= 0.5:
        result.reasons.append(f"Pressure variation of {pressure_drop:.2f} bar was observed")
    if result.anomaly_score >= 0.65:
        result.reasons.append(f"ML anomaly score of {result.anomaly_score:.2f} supports suspicion")
    if sensor_codes.get("flow_in") and sensor_codes.get("flow_out"):
        result.reasons.append(
            f"Compare inlet sensor {sensor_codes['flow_in']} with outlet sensor "
            f"{sensor_codes['flow_out']} to narrow the affected section"
        )

    severity = classify_severity(result.loss_percent)
    if severity is None:
        result.severity = None
        result.confidence = _confidence(result.loss_percent, sustained, pressure_drop, result.anomaly_score)
        return result

    result.severity = severity
    result.confidence = _confidence(result.loss_percent, sustained, pressure_drop, result.anomaly_score)
    result.is_leak = True

    if dry_run:
        return result

    duplicate = _recent_duplicate_exists(db, pipeline.id)
    explanation = {
        "loss_percent": round(result.loss_percent, 2),
        "loss_liters": round(result.loss_liters, 2),
        "sustained_abnormal_readings": sustained,
        "average_pressure_bar": round(avg_pressure, 3) if avg_pressure is not None else None,
        "pressure_variation_bar": round(pressure_drop, 3),
        "anomaly_score": round(result.anomaly_score, 3),
        "reasons": result.reasons,
        "location_hint": result.location_hint,
        "sensor_codes": sensor_codes,
        "disclaimer": (
            "Analysis identifies a suspicious pipeline section from sensor data; "
            "it cannot guarantee the exact physical leakage location."
        ),
    }

    event = LeakageEvent(
        pipeline_id=pipeline.id,
        zone_id=pipeline.zone_id,
        detected_at=utcnow(),
        loss_liters=result.loss_liters,
        loss_percent=result.loss_percent,
        severity=severity,
        confidence=result.confidence,
        status="open",
        method=result.method,
        explanation=explanation,
        reading_ids=result.reading_ids,
    )
    db.add(event)
    db.flush()
    result.event_id = event.id

    if not duplicate:
        alert = Alert(
            zone_id=pipeline.zone_id,
            pipeline_id=pipeline.id,
            leakage_event_id=event.id,
            event_type="leakage",
            severity=severity,
            title=f"Possible water leakage - {pipeline.code}",
            message=(
                f"Abnormal flow difference detected in {pipeline.name} ({pipeline.code}). "
                f"Loss: {result.loss_percent:.1f}% / {result.loss_liters:.0f} L. "
                f"Pressure: {avg_pressure:.2f} bar. Status: requires inspection."
                if avg_pressure is not None
                else f"Abnormal flow difference detected in {pipeline.name} ({pipeline.code}). "
                f"Loss: {result.loss_percent:.1f}% / {result.loss_liters:.0f} L."
            ),
            status="open",
            meta={
                "confidence": round(result.confidence, 3),
                "location_hint": result.location_hint,
                "severity": severity,
            },
        )
        db.add(alert)
        db.flush()
        result.alert_id = alert.id
        result.created = True

        log_event(
            db,
            f"Leakage alert generated for {pipeline.code} ({severity})",
            level="WARNING" if severity in {"low", "medium"} else "ERROR",
            module="detection",
            context={"pipeline_id": pipeline.id, "event_id": event.id, "alert_id": alert.id},
        )

    if commit:
        db.commit()

    return result


def analyze_all_pipelines(
    db: Session,
    *,
    minutes: int | None = None,
    dry_run: bool = False,
    commit: bool = True,
) -> list[DetectionResult]:
    pipelines = list(db.scalars(select(Pipeline).where(Pipeline.status == "active")).all())
    return _analyze_many(db, pipelines, minutes=minutes, dry_run=dry_run, commit=commit)


def _analyze_many(
    db: Session,
    pipelines: list[Pipeline],
    *,
    minutes: int | None,
    dry_run: bool,
    commit: bool,
) -> list[DetectionResult]:
    results: list[DetectionResult] = []
    for pipeline in pipelines:
        results.append(
            analyze_pipeline(
                db,
                pipeline,
                minutes=minutes,
                dry_run=dry_run,
                commit=False,
            )
        )
    if commit and not dry_run:
        db.commit()
    return results
