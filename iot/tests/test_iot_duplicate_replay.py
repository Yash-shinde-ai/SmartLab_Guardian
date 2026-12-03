from __future__ import annotations

import time
from uuid import uuid4

import pytest

from iot.backend import router as router_module


pytestmark = pytest.mark.usefixtures("shutdown_flags_must_remain_false")


def register(iot_client) -> None:
    response = iot_client.post(
        "/api/v1/iot/sensors/register",
        json={
            "sensor_id": "LD2410C-DUP-001",
            "device_id": "PC-IOT-DUP",
            "sensor_type": "HLK-LD2410C",
            "recorded_at": time.time(),
        },
    )
    assert response.status_code == 200


def reading(recorded_at: float, *, replayed: bool = False, event_id: str | None = None, state: str = "PRESENT"):
    return {
        "device_id": "PC-IOT-DUP",
        "sensor_id": "LD2410C-DUP-001",
        "event_id": event_id or str(uuid4()),
        "recorded_at": recorded_at,
        "replayed": replayed,
        "presence_detected": state == "PRESENT",
        "presence_state": state,
    }


def test_duplicate_event_returns_already_accepted_and_stores_one_row(iot_client):
    register(iot_client)
    payload = reading(time.time())
    first = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    second = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json()["status"] == "already_accepted"
    assert len(router_module._presence_readings) == 1


def test_replayed_event_inside_window_is_never_fresh(iot_client):
    register(iot_client)
    payload = reading(time.time() - 30, replayed=True)
    response = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert response.status_code == 202
    stored = router_module._presence_readings[payload["event_id"]]
    assert stored["is_fresh"] is False


def test_replayed_event_cannot_overwrite_recent_live_status(iot_client):
    register(iot_client)
    now = time.time()
    live = reading(now - 10)
    replayed = reading(now - 20, replayed=True, event_id=str(uuid4()), state="ABSENT")
    assert iot_client.post("/api/v1/iot/presence-readings", json=live).status_code == 202
    assert iot_client.post("/api/v1/iot/presence-readings", json=replayed).status_code == 202

    latest = router_module._latest_reading_by_device["PC-IOT-DUP"][1]
    assert latest["event_id"] == live["event_id"]
    assert latest["presence_state"] == "PRESENT"


def test_stale_delayed_event_stored_not_current(iot_client):
    register(iot_client)
    payload = reading(time.time() - 121)
    response = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert response.status_code == 202
    assert router_module._presence_readings[payload["event_id"]]["is_fresh"] is False
    assert "PC-IOT-DUP" not in router_module._latest_reading_by_device


def test_out_of_order_event_does_not_overwrite_newer_event(iot_client):
    register(iot_client)
    now = time.time()
    newer = reading(now - 5)
    older = reading(now - 20, state="ABSENT")
    assert iot_client.post("/api/v1/iot/presence-readings", json=newer).status_code == 202
    assert iot_client.post("/api/v1/iot/presence-readings", json=older).status_code == 202

    latest = router_module._latest_reading_by_device["PC-IOT-DUP"][1]
    assert latest["event_id"] == newer["event_id"]
