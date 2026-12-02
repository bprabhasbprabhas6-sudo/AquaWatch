"""WebSocket refresh signal tests."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_refresh_signal_after_reading(client: TestClient, auth_headers: dict):
    with client.websocket_connect("/ws/dashboard") as websocket:
        assert websocket.receive_json()["type"] == "connected"

        pipelines = client.get("/api/pipelines", headers=auth_headers).json()
        response = client.post(
            "/api/sensors/readings",
            json={
                "pipeline_id": pipelines[0]["id"],
                "pressure_bar": 3.0,
                "source": "manual",
            },
            headers=auth_headers,
        )
        assert response.status_code == 201

        message = websocket.receive_json()
        assert message["type"] == "refresh"
        assert message["reason"] == "sensor_reading"
