from __future__ import annotations

import logging
import time
from uuid import uuid4

from starlette.testclient import TestClient

from backend.app.main import app
from backend.app.schemas.schemas import DeviceResponse


def _register(client: TestClient, device_id: str) -> str:
    response = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": "DEVICE-AUTH-LAB",
        },
        headers={"X-Device-Token": ""},
    )
    assert response.status_code == 200
    return response.json()["device_token"]


def test_registration_returns_token_but_device_response_schema_does_not():
    client = TestClient(app)
    token = _register(client, f"PC-AUTH-{uuid4().hex[:6]}")
    assert token
    assert "device_token" not in DeviceResponse.model_fields


def test_valid_device_token_accepts_telemetry():
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    token = _register(client, device_id)
    response = client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": token},
    )
    assert response.status_code == 202


def test_missing_device_token_returns_401():
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    _register(client, device_id)
    response = client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": ""},
    )
    assert response.status_code == 401


def test_wrong_device_token_returns_403():
    client = TestClient(app)
    device_a = f"PC-AUTH-A-{uuid4().hex[:6]}"
    device_b = f"PC-AUTH-B-{uuid4().hex[:6]}"
    token_a = _register(client, device_a)
    _register(client, device_b)
    response = client.post(
        "/api/v1/activity",
        json={
            "event_id": str(uuid4()),
            "device_id": device_b,
            "recorded_at": time.time(),
            "idle_seconds": 1,
        },
        headers={"X-Device-Token": token_a},
    )
    assert response.status_code == 403


def test_raw_token_never_appears_in_device_auth_logs(caplog):
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    token = _register(client, device_id)
    caplog.set_level(logging.INFO, logger="backend.device_auth")
    client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": token},
    )
    assert token not in caplog.text


def test_both_energy_routes_require_and_accept_device_token():
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    token = _register(client, device_id)
    payload = {
        "device_id": device_id,
        "duration_seconds": 3600,
        "power_watts": 100,
    }
    for path in ("/api/v1/analytics/energy/estimate", "/api/v1/energy/estimate"):
        assert client.post(path, json=payload, headers={"X-Device-Token": ""}).status_code == 401
        response = client.post(
            path,
            json=payload,
            headers={"X-Device-Token": token},
        )
        assert response.status_code == 200


def test_heartbeat_rejects_unregistered_device():
    client = TestClient(app)
    response = client.post(
        "/api/v1/devices/PC-NOT-REGISTERED/heartbeat",
        json={"device_id": "PC-NOT-REGISTERED"},
        headers={"X-Device-Token": "invalid-token"},
    )
    assert response.status_code == 401
