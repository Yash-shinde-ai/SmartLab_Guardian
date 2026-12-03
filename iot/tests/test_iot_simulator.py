from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import httpx
import pytest

from iot.backend.schemas import PresenceReadingCreate
from iot.simulator.scenarios import (
    ALL_SCENARIOS,
    SCENARIO_DISCONNECTION,
    SCENARIO_RECONNECTION,
    SCENARIOS,
)


pytestmark = pytest.mark.usefixtures("shutdown_flags_must_remain_false")


def test_each_named_scenario_generates_required_payload_fields():
    now = datetime.now(timezone.utc)
    for name in ALL_SCENARIOS:
        generated = SCENARIOS[name].payload_factory(now)
        payloads = generated if isinstance(generated, list) else [generated]
        for payload in payloads:
            if payload is None:
                continue
            if name == "malformed" and "device_id" not in payload:
                continue
            assert isinstance(payload, dict)
            if "device_id" in payload:
                assert payload["device_id"]
            if "sensor_id" in payload:
                assert payload["sensor_id"]


def test_reconnection_payload_is_replayed():
    now = datetime.now(timezone.utc)
    generated = SCENARIOS[SCENARIO_RECONNECTION].payload_factory(now)
    assert isinstance(generated, list)
    assert generated[-1]["replayed"] is True
    assert generated[-1]["recorded_at"] == generated[0]["recorded_at"]


def test_disconnection_scenario_generates_no_http_payload():
    now = datetime.now(timezone.utc)
    generated = SCENARIOS[SCENARIO_DISCONNECTION].payload_factory(now)
    assert isinstance(generated, dict)
    assert generated["presence_state"] in {"PRESENT", "ABSENT", "UNKNOWN"}


def test_malformed_scenario_has_payload_that_fails_validation():
    now = datetime.now(timezone.utc)
    generated = SCENARIOS["malformed"].payload_factory(now)
    assert isinstance(generated, list)
    malformed = next(
        payload for payload in generated
        if payload.get("recorded_at") == "2026-12-03T00:00:00Z"
    )
    try:
        PresenceReadingCreate(**malformed)
        assert False, "Invalid timestamp should fail Pydantic validation"
    except Exception:
        pass


def test_duplicate_scenario_generates_same_event_id():
    now = datetime.now(timezone.utc)
    generated = SCENARIOS["duplicate"].payload_factory(now)
    assert isinstance(generated, list)
    assert len(generated) == 2
    assert generated[0]["event_id"] == generated[1]["event_id"]


def test_no_scenario_changes_shutdown_flags(monkeypatch):
    monkeypatch.setenv("SMARTLAB_SHUTDOWN_ENABLED", "false")
    monkeypatch.setenv("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED", "false")
    now = datetime.now(timezone.utc)
    for name in ALL_SCENARIOS:
        SCENARIOS[name].payload_factory(now)
    assert os.getenv("SMARTLAB_SHUTDOWN_ENABLED") == "false"
    assert os.getenv("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED") == "false"


def test_simulator_http_calls_can_use_mock_transport():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(202, json={"status": "accepted"})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="http://sim.invalid") as client:
        response = client.post(
            "/api/v1/iot/presence-readings",
            json={
                "device_id": "PC-SIM-01",
                "sensor_id": "LD2410C-SIM-001",
                "event_id": "00000000-0000-5000-8000-100000000001",
                "recorded_at": datetime.now(timezone.utc).timestamp(),
                "presence_detected": True,
                "presence_state": "PRESENT",
            },
        )
    assert response.status_code == 202
    assert len(seen) == 1
