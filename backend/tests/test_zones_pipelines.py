"""Zone and pipeline registry tests."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient


def test_zone_and_pipeline_crud(client: TestClient, auth_headers: dict):
    suffix = uuid4().hex[:8]
    zone_payload = {
        "name": f"Test Zone {suffix}",
        "code": f"TZ-{suffix}",
        "description": "Automated test zone",
        "latitude": 28.6,
        "longitude": 77.2,
    }
    zone_response = client.post("/api/zones", json=zone_payload, headers=auth_headers)
    assert zone_response.status_code == 201, zone_response.text
    zone = zone_response.json()
    assert zone["code"] == zone_payload["code"]

    duplicate = client.post("/api/zones", json=zone_payload, headers=auth_headers)
    assert duplicate.status_code == 409

    pipeline_response = client.post(
        "/api/pipelines",
        json={
            "zone_id": zone["id"],
            "code": f"TP-{suffix}",
            "name": "Test Pipeline",
            "diameter_mm": 200,
            "length_m": 1000,
            "material": "HDPE",
        },
        headers=auth_headers,
    )
    assert pipeline_response.status_code == 201, pipeline_response.text
    pipeline = pipeline_response.json()
    assert pipeline["zone_name"] == zone_payload["name"]

    patched = client.patch(
        f"/api/pipelines/{pipeline['id']}", json={"status": "maintenance"}, headers=auth_headers
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "maintenance"

    listed = client.get(
        f"/api/pipelines?zone_id={zone['id']}&status=maintenance", headers=auth_headers
    )
    assert listed.status_code == 200
    assert any(item["id"] == pipeline["id"] for item in listed.json())


def test_sensor_registration(client: TestClient, auth_headers: dict):
    suffix = uuid4().hex[:8]
    zones = client.get("/api/zones", headers=auth_headers).json()
    zone = zones[0]

    response = client.post(
        "/api/sensors",
        json={
            "code": f"TS-{suffix}",
            "name": "Test Pressure Sensor",
            "sensor_type": "pressure",
            "unit": "bar",
            "zone_id": zone["id"],
            "status": "active",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["sensor_type"] == "pressure"
