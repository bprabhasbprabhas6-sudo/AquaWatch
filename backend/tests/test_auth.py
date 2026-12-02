"""Authentication and role-based access tests."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient


def test_health_is_public(client: TestClient):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["sensor_readings"] > 0
    assert body["mqtt_running"] is False


def test_dashboard_websocket_sends_connected(client: TestClient):
    with client.websocket_connect("/ws/dashboard") as websocket:
        message = websocket.receive_json()
    assert message["type"] == "connected"


def test_login_success_and_failure(client: TestClient):
    success = client.post(
        "/api/auth/login", json={"username": "admin", "password": "Admin@123"}
    )
    assert success.status_code == 200
    body = success.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["role_name"] == "Super Admin"

    failure = client.post(
        "/api/auth/login", json={"username": "admin", "password": "Wrong@123"}
    )
    assert failure.status_code == 401


def test_rbac_blocks_general_user(client: TestClient):
    login = client.post(
        "/api/auth/login", json={"username": "viewer", "password": "Viewer@123"}
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    response = client.get("/api/users", headers=headers)
    assert response.status_code == 403

    allowed = client.get("/api/zones", headers=headers)
    assert allowed.status_code == 200


def test_user_create_login_and_password_reset(client: TestClient, auth_headers: dict):
    roles = client.get("/api/roles", headers=auth_headers).json()
    analyst_role = next(role for role in roles if role["name"] == "Analyst")
    suffix = uuid4().hex[:8]
    username = f"test_analyst_{suffix}"

    created = client.post(
        "/api/users",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "full_name": "Test Analyst",
            "password": "Initial@123",
            "role_id": analyst_role["id"],
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text

    first_login = client.post(
        "/api/auth/login", json={"username": username, "password": "Initial@123"}
    )
    assert first_login.status_code == 200

    reset_request = client.post(
        "/api/auth/forgot-password", json={"email": f"{username}@example.com"}
    )
    assert reset_request.status_code == 200
    token = reset_request.json()["reset_token"]

    reset = client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "Updated@123"},
    )
    assert reset.status_code == 200

    second_login = client.post(
        "/api/auth/login", json={"username": username, "password": "Updated@123"}
    )
    assert second_login.status_code == 200
