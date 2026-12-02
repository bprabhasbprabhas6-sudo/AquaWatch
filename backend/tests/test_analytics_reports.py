"""Analytics, reporting, simulation and tank monitoring tests."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_dashboard_kpis_derive_from_database(client: TestClient, auth_headers: dict):
    response = client.get("/api/analytics/dashboard", headers=auth_headers)
    assert response.status_code == 200
    kpis = response.json()
    assert kpis["total_distributed_liters"] > 0
    assert kpis["total_consumed_liters"] > 0
    assert kpis["estimated_loss_liters"] >= 0
    assert 0 <= kpis["distribution_efficiency_pct"] <= 100
    assert kpis["total_pipelines"] >= 5
    assert kpis["active_sensors"] >= 5
    assert kpis["data_mode"] in {"Simulation Mode", "Mixed Mode"}
    assert kpis["latest_reading_at"] is not None


def test_consumption_and_loss_analytics(client: TestClient, auth_headers: dict):
    consumption = client.get(
        "/api/analytics/consumption?group_by=day&days=7", headers=auth_headers
    )
    assert consumption.status_code == 200
    body = consumption.json()
    assert body["labels"]
    assert body["series"]
    assert len(body["totals"]) == len(body["labels"])

    loss = client.get("/api/analytics/water-loss?days=7", headers=auth_headers)
    assert loss.status_code == 200
    loss_body = loss.json()
    assert loss_body["by_pipeline"]
    assert loss_body["summary"]["loss_percent"] > 0
    assert any(item["pipeline"] == "B-102" for item in loss_body["by_pipeline"])

    pressure = client.get("/api/analytics/pressure?hours=24", headers=auth_headers)
    assert pressure.status_code == 200
    assert pressure.json()["series"]

    priorities = client.get("/api/analytics/maintenance-priorities", headers=auth_headers)
    assert priorities.status_code == 200
    assert priorities.json()
    assert priorities.json()[0]["score"] >= 0

    network = client.get("/api/analytics/network-map", headers=auth_headers)
    assert network.status_code == 200
    assert len(network.json()["zones"]) >= 3


def test_reports_json_and_exports(client: TestClient, auth_headers: dict):
    report = client.get("/api/reports/monthly", headers=auth_headers)
    assert report.status_code == 200
    body = report.json()
    assert "summary" in body
    assert body["zones"]

    leakage_report = client.get("/api/reports/leakage", headers=auth_headers)
    assert leakage_report.status_code == 200
    assert "leakages" in leakage_report.json()

    pdf = client.get("/api/reports/export?format=pdf", headers=auth_headers)
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")

    xlsx = client.get("/api/reports/export?format=xlsx", headers=auth_headers)
    assert xlsx.status_code == 200
    assert xlsx.content.startswith(b"PK")


def test_tank_update_and_history(client: TestClient, auth_headers: dict):
    tanks = client.get("/api/tanks", headers=auth_headers).json()
    assert tanks
    tank = tanks[0]
    updated = client.patch(
        f"/api/tanks/{tank['id']}", json={"current_level_pct": 25}, headers=auth_headers
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "low"

    history = client.get(f"/api/tanks/{tank['id']}/history", headers=auth_headers)
    assert history.status_code == 200
    assert history.json()


def test_simulation_tick(client: TestClient, auth_headers: dict):
    status = client.get("/api/simulation/status", headers=auth_headers)
    assert status.status_code == 200
    assert status.json()["total_readings"] > 0

    tick = client.post("/api/simulation/tick", headers=auth_headers)
    assert tick.status_code == 200
    assert tick.json()["readings_created"] >= 5
