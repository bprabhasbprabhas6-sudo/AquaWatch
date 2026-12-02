"""Optional MQTT listener for live sensor data.

REST ingestion is always available. MQTT is enabled only when MQTT_ENABLED=true
and paho-mqtt is installed, so the project runs without IoT hardware by default.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..database.base import SessionLocal
from ..models import Pipeline
from ..schemas import ReadingCreate
from .detection import analyze_pipeline
from .ingestion import create_reading_record
from .log_service import log_event
from .realtime import realtime_manager

_client: Any | None = None


def mqtt_running() -> bool:
    return bool(_client and getattr(_client, "is_connected", lambda: False)())


def _sensor_code_from_topic(topic: str) -> str | None:
    parts = topic.split("/")
    template = settings.mqtt_topic.split("/")
    if len(parts) == len(template) and "+" in template:
        return parts[template.index("+")]
    return None


def _normalize_payload(item: dict[str, Any], topic: str) -> dict[str, Any]:
    data = dict(item)
    aliases = {
        "flow_in": "flow_in_lpm",
        "flow_out": "flow_out_lpm",
        "pressure": "pressure_bar",
        "level": "tank_level_pct",
        "volume_in": "volume_in_liters",
        "volume_out": "volume_out_liters",
    }
    for alias, canonical in aliases.items():
        if canonical not in data and alias in data:
            data[canonical] = data.pop(alias)
    if not data.get("sensor_code") and not data.get("sensor_id"):
        sensor_code = _sensor_code_from_topic(topic)
        if sensor_code:
            data["sensor_code"] = sensor_code
    data.setdefault("source", "live")
    return data


def _log_error(message: str, context: dict[str, Any] | None = None) -> None:
    with SessionLocal() as db:
        log_event(db, message, level="ERROR", module="mqtt", context=context or {})
        db.commit()


def _on_message(client: Any, userdata: Any, message: Any) -> None:
    try:
        decoded = json.loads(message.payload.decode("utf-8"))
        items = decoded if isinstance(decoded, list) else [decoded]
        if not isinstance(items, list):
            raise ValueError("MQTT payload must be an object or list of objects")

        with SessionLocal() as db:
            pipeline_ids: set[int] = set()
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError("Each MQTT reading must be a JSON object")
                payload = ReadingCreate(**_normalize_payload(item, message.topic))
                reading = create_reading_record(db, payload)
                if reading.pipeline_id:
                    pipeline_ids.add(reading.pipeline_id)
            log_event(
                db,
                f"Received {len(items)} MQTT sensor reading(s)",
                module="mqtt",
                context={"topic": message.topic},
            )
            db.commit()

            for pipeline_id in pipeline_ids:
                with SessionLocal() as analysis_db:
                    pipeline = analysis_db.get(Pipeline, pipeline_id)
                    if pipeline:
                        analyze_pipeline(analysis_db, pipeline, minutes=180, commit=True)
            realtime_manager.notify({"type": "refresh", "reason": "mqtt_reading"})
    except Exception as exc:  # pragma: no cover - external hardware path
        _log_error(f"MQTT message rejected: {exc}", {"topic": getattr(message, "topic", "")})


def start_mqtt_listener() -> bool:
    """Start the background MQTT client. Returns False when unavailable/disabled."""
    global _client
    if not settings.mqtt_enabled or _client is not None:
        return False
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        _log_error("MQTT_ENABLED=true but paho-mqtt is not installed")
        return False

    try:
        client = mqtt.Client()
        client.on_message = _on_message
        if settings.mqtt_username:
            client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        if settings.mqtt_use_tls:
            client.tls_set()
        client.connect(settings.mqtt_broker_host, settings.mqtt_broker_port, 60)
        client.subscribe(settings.mqtt_topic)
        client.loop_start()
        _client = client
        with SessionLocal() as db:
            log_event(
                db,
                f"MQTT listener connected to {settings.mqtt_broker_host}:{settings.mqtt_broker_port}",
                module="mqtt",
                context={"topic": settings.mqtt_topic},
            )
            db.commit()
        return True
    except Exception as exc:  # pragma: no cover - broker connectivity varies
        _log_error(f"MQTT listener failed to start: {exc}")
        return False


def stop_mqtt_listener() -> None:
    global _client
    if _client is None:
        return
    try:
        _client.loop_stop()
        _client.disconnect()
    finally:
        _client = None
