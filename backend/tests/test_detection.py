"""Leakage detection, anomaly scoring and alert lifecycle tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _create_pipeline(client: TestClient, headers: dict, code_prefix: str) -> dict:
    suffix = uuid4().hex[:8]
    zone = client.post(
        "/api/zones",
        json={"name": f"Detection Zone {suffix}", "code": f"DZ-{suffix}"},
        headers=headers,
    ).json()
    pipeline = client.post(
        "/api/pipelines",
        json={
            "zone_id": zone["id"],
            "code": f"{code_prefix}-{suffix}",
            "name": "Detection Test Pipeline",
            "diameter_mm": 200,
            "length_m": 1000,
        },
        headers=headers,
    )
    assert pipeline.status_code == 201, pipeline.text
    return pipeline.json()


def _submit_readings(
    client: TestClient,
    headers: dict,
    pipeline_id: int,
    *,
    loss_ratio: float,
    pressure: float,
) -> None:
    now = _utcnow()
    for minutes_ago in (3, 2, 1):
        response = client.post(
            "/api/sensors/readings",
            json={
                "pipeline_id": pipeline_id,
                "recorded_at": (now - timedelta(minutes=minutes_ago)).isoformat(),
                "flow_in_lpm": 100,
                "flow_out_lpm": round(100 * (1 - loss_ratio), 2),
                "pressure_bar": pressure,
                "volume_in_liters": 1000,
                "volume_out_liters": round(1000 * (1 - loss_ratio), 2),
                "source": "manual",
            },
            headers=headers,
        )
        assert response.status_code == 201, response.text


def test_reading_validation_and_quality_flag(client: TestClient, auth_headers: dict):
    empty = client.post("/api/sensors/readings", json={"zone_id": 1}, headers=auth_headers)
    assert empty.status_code == 422

    pipelines = client.get("/api/pipelines", headers=auth_headers).json()
    pipeline_id = pipelines[0]["id"]
    invalid = client.post(
        "/api/sensors/readings",
        json={
            "pipeline_id": pipeline_id,
            "flow_in_lpm": 100,
            "flow_out_lpm": 140,
            "source": "manual",
        },
        headers=auth_headers,
    )
    assert invalid.status_code == 201
    assert invalid.json()["reading"]["is_valid"] is False
    assert invalid.json()["reading"]["quality_flag"] == "flow_out_gt_in"


def test_leakage_detection_creates_event_alert_and_explanation(
    client: TestClient, auth_headers: dict
):
    pipeline = _create_pipeline(client, auth_headers, "LK")
    _submit_readings(client, auth_headers, pipeline["id"], loss_ratio=0.40, pressure=1.1)

    # Ingestion auto-detects leaks. Resolve that alert so manual analysis can
    # demonstrate a fresh event/alert pair without hitting duplicate suppression.
    auto_alerts = client.get(
        f"/api/alerts?pipeline_id={pipeline['id']}", headers=auth_headers
    ).json()
    assert auto_alerts
    for alert in auto_alerts:
        resolved = client.patch(
            f"/api/alerts/{alert['id']}", json={"status": "resolved"}, headers=auth_headers
        )
        assert resolved.status_code == 200

    dry_run = client.post(
        "/api/leakages/analyze",
        json={"pipeline_id": pipeline["id"], "minutes": 30, "dry_run": True},
        headers=auth_headers,
    )
    assert dry_run.status_code == 200, dry_run.text
    dry_result = dry_run.json()["results"][0]
    assert dry_result["is_leak"] is True
    assert dry_result["severity"] in {"high", "critical"}
    assert dry_result["event_id"] is None
    assert dry_result["reasons"]

    analyze = client.post(
        "/api/leakages/analyze",
        json={"pipeline_id": pipeline["id"], "minutes": 30, "dry_run": False},
        headers=auth_headers,
    )
    assert analyze.status_code == 200, analyze.text
    result = analyze.json()["results"][0]
    assert result["event_id"] is not None
    assert result["alert_id"] is not None
    assert result["confidence"] >= 0.5

    events = client.get(
        f"/api/leakages?pipeline_id={pipeline['id']}", headers=auth_headers
    ).json()
    assert events
    event = events[0]
    assert event["pipeline_code"] == pipeline["code"]
    assert event["severity"] in {"high", "critical"}
    assert event["explanation"]["reasons"]

    anomalies = client.get(
        f"/api/anomalies?pipeline_id={pipeline['id']}", headers=auth_headers
    ).json()
    assert anomalies
    assert any(item["model"] in {"isolation-forest", "statistical-zscore"} for item in anomalies)

    alerts = client.get(
        f"/api/alerts?pipeline_id={pipeline['id']}", headers=auth_headers
    ).json()
    assert alerts
    assert alerts[0]["status"] in {"open", "acknowledged"}


def test_normal_pipeline_is_not_flagged(client: TestClient, auth_headers: dict):
    pipeline = _create_pipeline(client, auth_headers, "NM")
    _submit_readings(client, auth_headers, pipeline["id"], loss_ratio=0.02, pressure=3.2)

    response = client.post(
        "/api/leakages/analyze",
        json={"pipeline_id": pipeline["id"], "minutes": 30, "dry_run": True},
        headers=auth_headers,
    )
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["is_leak"] is False
    assert result["severity"] is None


def test_alert_lifecycle_and_maintenance_update(client: TestClient, auth_headers: dict):
    open_alerts = client.get("/api/alerts?status=open", headers=auth_headers).json()
    assert open_alerts
    alert = open_alerts[0]

    acknowledged = client.patch(
        f"/api/alerts/{alert['id']}", json={"status": "acknowledged"}, headers=auth_headers
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["status"] == "acknowledged"
    assert acknowledged.json()["acknowledged_at"] is not None

    resolved = client.patch(
        f"/api/alerts/{alert['id']}", json={"status": "resolved"}, headers=auth_headers
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolved_at"] is not None

    pipelines = client.get("/api/pipelines", headers=auth_headers).json()
    pipeline_id = pipelines[0]["id"]
    created = client.post(
        "/api/maintenance",
        json={
            "pipeline_id": pipeline_id,
            "alert_id": alert["id"],
            "title": "Inspect selected section",
            "description": "Automated lifecycle test",
            "priority": "high",
            "status": "scheduled",
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    record_id = created.json()["id"]

    in_progress = client.patch(
        f"/api/maintenance/{record_id}", json={"status": "in_progress"}, headers=auth_headers
    )
    assert in_progress.status_code == 200
    assert in_progress.json()["started_at"] is not None

    completed = client.patch(
        f"/api/maintenance/{record_id}",
        json={"status": "completed", "resolution_summary": "Joint sealed"},
        headers=auth_headers,
    )
    assert completed.status_code == 200
    assert completed.json()["completed_at"] is not None
    assert completed.json()["resolution_summary"] == "Joint sealed"
