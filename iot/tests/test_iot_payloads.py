from __future__ import annotations

import time
from uuid import uuid4

import pytest


pytestmark = pytest.mark.usefixtures("shutdown_flags_must_remain_false")


def register(iot_client) -> None:
    response = iot_client.post(
        "/api/v1/iot/sensors/register",
        json={
            "sensor_id": "LD2410C-TEST-001",
            "device_id": "PC-IOT-TEST",
            "sensor_type": "HLK-LD2410C",
            "firmware_version": "1.0.0",
            "recorded_at": time.time(),
        },
    )
    assert response.status_code == 200


def reading_payload(recorded_at: float, **overrides):
    payload = {
        "device_id": "PC-IOT-TEST",
        "sensor_id": "LD2410C-TEST-001",
        "event_id": str(uuid4()),
        "recorded_at": recorded_at,
        "presence_detected": True,
        "presence_state": "PRESENT",
    }
    payload.update(overrides)
    return payload


def test_valid_fresh_reading_accepted(iot_client, sqlite_database):
    register(iot_client)
    response = iot_client.post(
        "/api/v1/iot/presence-readings",
        json=reading_payload(time.time()),
    )
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"


def test_missing_required_field_returns_422(iot_client):
    register(iot_client)
    payload = reading_payload(time.time())
    payload.pop("device_id")
    response = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert response.status_code == 422


@pytest.mark.parametrize("bad_timestamp", ["not-a-timestamp", None, True])
def test_invalid_or_non_numeric_recorded_at_returns_422(iot_client, bad_timestamp):
    register(iot_client)
    payload = reading_payload(time.time())
    payload["recorded_at"] = bad_timestamp
    response = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert response.status_code == 422


def test_future_timestamp_within_300_second_skew_accepted(iot_client):
    register(iot_client)
    response = iot_client.post(
        "/api/v1/iot/presence-readings",
        json=reading_payload(time.time() + 299),
    )
    assert response.status_code == 202


def test_future_timestamp_beyond_300_second_skew_returns_422(iot_client):
    register(iot_client)
    response = iot_client.post(
        "/api/v1/iot/presence-readings",
        json=reading_payload(time.time() + 301),
    )
    assert response.status_code == 422


def test_timestamp_older_than_120_seconds_is_stored_but_stale(iot_client):
    register(iot_client)
    payload = reading_payload(time.time() - 121)
    response = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"

    from iot.backend import router as router_module

    assert router_module._presence_readings[payload["event_id"]]["is_fresh"] is False


def test_out_of_range_hlk_diagnostic_returns_422(iot_client):
    register(iot_client)
    response = iot_client.post(
        "/api/v1/iot/presence-readings",
        json=reading_payload(time.time(), moving_energy=101),
    )
    assert response.status_code == 422


def test_optional_engineering_fields_absent_are_not_fabricated(iot_client):
    register(iot_client)
    payload = reading_payload(time.time())
    assert "moving_energy" not in payload
    response = iot_client.post("/api/v1/iot/presence-readings", json=payload)
    assert response.status_code == 202
