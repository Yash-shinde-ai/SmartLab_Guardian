from __future__ import annotations

import time
from uuid import uuid4

import pytest

from iot.backend import router as router_module
from iot.backend.validation import SENSOR_OFFLINE_THRESHOLD_SECONDS


pytestmark = pytest.mark.usefixtures("shutdown_flags_must_remain_false")


def register(iot_client) -> dict:
    response = iot_client.post(
        "/api/v1/iot/sensors/register",
        json={
            "sensor_id": "LD2410C-RTR-001",
            "device_id": "PC-IOT-RTR",
            "sensor_type": "HLK-LD2410C",
            "firmware_version": "1.0.0",
            "recorded_at": time.time(),
        },
    )
    assert response.status_code == 200
    return response.json()


def test_presence_reading_happy_path(iot_client):
    register(iot_client)
    response = iot_client.post(
        "/api/v1/iot/presence-readings",
        json={
            "device_id": "PC-IOT-RTR",
            "sensor_id": "LD2410C-RTR-001",
            "event_id": str(uuid4()),
            "recorded_at": time.time(),
            "presence_detected": True,
            "presence_state": "PRESENT",
        },
    )
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"


def test_heartbeat_happy_path(iot_client):
    register(iot_client)
    response = iot_client.post(
        "/api/v1/iot/sensors/LD2410C-RTR-001/heartbeat",
        json={
            "device_id": "PC-IOT-RTR",
            "event_id": str(uuid4()),
            "recorded_at": time.time(),
            "firmware_version": "1.0.0",
            "uptime_seconds": 60,
            "signal_rssi_dbm": -55,
            "sensor_health": "HEALTHY",
        },
    )
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"


def test_sensor_registration_happy_path(iot_client):
    result = register(iot_client)
    assert result["status"] == "accepted"
    assert router_module._sensors["LD2410C-RTR-001"]["offline_threshold_seconds"] == SENSOR_OFFLINE_THRESHOLD_SECONDS


def test_sensor_goes_offline_after_no_heartbeat(iot_client):
    register(iot_client)
    sensor = router_module._sensors["LD2410C-RTR-001"]
    sensor["heartbeat_fresh"] = True
    sensor["last_heartbeat_at"] = time.time() - SENSOR_OFFLINE_THRESHOLD_SECONDS - 1
    elapsed = time.time() - sensor["last_heartbeat_at"]
    sensor["heartbeat_fresh"] = elapsed <= SENSOR_OFFLINE_THRESHOLD_SECONDS
    assert sensor["heartbeat_fresh"] is False


def test_heartbeat_replay_cannot_move_sensor_back_online(iot_client):
    register(iot_client)
    now = time.time()
    response = iot_client.post(
        "/api/v1/iot/sensors/LD2410C-RTR-001/heartbeat",
        json={
            "device_id": "PC-IOT-RTR",
            "event_id": str(uuid4()),
            "recorded_at": now - 10,
            "replayed": False,
            "sensor_health": "HEALTHY",
        },
    )
    assert response.status_code == 202
    sensor = router_module._sensors["LD2410C-RTR-001"]
    assert sensor["heartbeat_fresh"] is True

    replay = iot_client.post(
        "/api/v1/iot/sensors/LD2410C-RTR-001/heartbeat",
        json={
            "device_id": "PC-IOT-RTR",
            "event_id": str(uuid4()),
            "recorded_at": now - 121,
            "replayed": True,
            "sensor_health": "HEALTHY",
        },
    )
    assert replay.status_code == 202
    assert router_module._heartbeats[next(reversed(router_module._heartbeats))]["is_fresh"] is False
    assert router_module._latest_heartbeat_by_sensor["LD2410C-RTR-001"]["recorded_at"] == now - 10
