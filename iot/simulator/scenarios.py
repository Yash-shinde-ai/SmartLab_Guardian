from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID


SCENARIO_PRESENCE = "presence"
SCENARIO_ABSENCE = "absence"
SCENARIO_DISCONNECTION = "network-disconnection"
SCENARIO_RECONNECTION = "network-reconnection"
SCENARIO_MALFORMED = "malformed"
SCENARIO_DUPLICATE = "duplicate"
SCENARIO_REPLAYED = "replayed"
SCENARIO_STALE = "stale"

ALL_SCENARIOS = (
    SCENARIO_PRESENCE,
    SCENARIO_ABSENCE,
    SCENARIO_DISCONNECTION,
    SCENARIO_RECONNECTION,
    SCENARIO_MALFORMED,
    SCENARIO_DUPLICATE,
    SCENARIO_REPLAYED,
    SCENARIO_STALE,
)


@dataclass(frozen=True)
class ScenarioEvent:
    name: str
    description: str
    payload_factory: Callable[[datetime], dict[str, Any] | list[dict[str, Any]] | None]


def _uuid(name: str) -> str:
    return str(UUID(f"00000000-0000-5000-8000-{str(name).zfill(12)}"))


def _base_payload(
    *,
    recorded_at: float,
    event_name: str,
    presence_detected: bool,
    presence_state: str,
    replayed: bool = False,
) -> dict[str, Any]:
    return {
        "device_id": "PC-SIM-01",
        "sensor_id": "LD2410C-SIM-001",
        "event_id": _uuid(event_name),
        "recorded_at": recorded_at,
        "replayed": replayed,
        "presence_detected": presence_detected,
        "presence_state": presence_state,
        "moving_distance_cm": 85 if presence_detected else None,
        "stationary_distance_cm": 95 if presence_detected else None,
        "moving_energy": 42 if presence_detected else 0,
        "stationary_energy": 18 if presence_detected else 0,
        "detection_distance_cm": 95 if presence_detected else 0,
        "signal_rssi_dbm": -62,
        "firmware_version": "1.0.0-sim",
        "uptime_seconds": 3600.0,
    }


def _presence(now: datetime) -> dict[str, Any]:
    return _base_payload(
        recorded_at=now.timestamp(),
        event_name="100000000001",
        presence_detected=True,
        presence_state="PRESENT",
    )


def _absence(now: datetime) -> dict[str, Any]:
    return _base_payload(
        recorded_at=now.timestamp(),
        event_name="100000000002",
        presence_detected=False,
        presence_state="ABSENT",
    )


def _disconnection(now: datetime) -> dict[str, Any]:
    return _base_payload(
        recorded_at=now.timestamp(),
        event_name="100000000003",
        presence_detected=True,
        presence_state="PRESENT",
    )


def _reconnection(now: datetime) -> list[dict[str, Any]]:
    original = now.timestamp() - 30.0
    event = _base_payload(
        recorded_at=original,
        event_name="100000000004",
        presence_detected=False,
        presence_state="ABSENT",
    )
    replay = dict(event)
    replay["replayed"] = True
    return [event, replay]


def _malformed(now: datetime) -> list[dict[str, Any]]:
    missing_required = {
        "sensor_id": "LD2410C-SIM-001",
        "recorded_at": now.timestamp(),
        "presence_detected": True,
        "presence_state": "PRESENT",
    }
    invalid_timestamp = _base_payload(
        recorded_at=now.timestamp(),
        event_name="100000000005",
        presence_detected=True,
        presence_state="PRESENT",
    )
    invalid_timestamp["recorded_at"] = "2026-12-03T00:00:00Z"
    out_of_range = _base_payload(
        recorded_at=now.timestamp(),
        event_name="100000000006",
        presence_detected=True,
        presence_state="PRESENT",
    )
    out_of_range["moving_energy"] = 101
    return [missing_required, invalid_timestamp, out_of_range]


def _duplicate(now: datetime) -> list[dict[str, Any]]:
    event = _base_payload(
        recorded_at=now.timestamp(),
        event_name="100000000007",
        presence_detected=True,
        presence_state="PRESENT",
    )
    return [event, dict(event)]


def _replayed(now: datetime) -> dict[str, Any]:
    return _base_payload(
        recorded_at=now.timestamp() - 30.0,
        event_name="100000000008",
        presence_detected=True,
        presence_state="PRESENT",
        replayed=True,
    )


def _stale(now: datetime) -> dict[str, Any]:
    return _base_payload(
        recorded_at=now.timestamp() - 121.0,
        event_name="100000000009",
        presence_detected=False,
        presence_state="ABSENT",
    )


def registration_payload(now: datetime) -> dict[str, Any]:
    return {
        "sensor_id": "LD2410C-SIM-001",
        "device_id": "PC-SIM-01",
        "sensor_type": "HLK-LD2410C",
        "firmware_version": "1.0.0-sim",
        "recorded_at": now.timestamp(),
        "replayed": False,
    }


def heartbeat_payload(now: datetime, replayed: bool = False) -> dict[str, Any]:
    return {
        "device_id": "PC-SIM-01",
        "event_id": _uuid("200000000001"),
        "recorded_at": now.timestamp(),
        "replayed": replayed,
        "firmware_version": "1.0.0-sim",
        "uptime_seconds": 3600.0,
        "signal_rssi_dbm": -62,
        "sensor_health": "HEALTHY",
    }


SCENARIOS: dict[str, ScenarioEvent] = {
    SCENARIO_PRESENCE: ScenarioEvent(
        "presence",
        "Normal fresh presence detected event",
        _presence,
    ),
    SCENARIO_ABSENCE: ScenarioEvent(
        "absence",
        "Normal fresh absence detected event",
        _absence,
    ),
    SCENARIO_DISCONNECTION: ScenarioEvent(
        "network-disconnection",
        "Stop sending and simulate a configurable network recovery gap",
        _disconnection,
    ),
    SCENARIO_RECONNECTION: ScenarioEvent(
        "network-reconnection",
        "Replay a buffered event with its original timestamp",
        _reconnection,
    ),
    SCENARIO_MALFORMED: ScenarioEvent(
        "malformed",
        "Missing field, invalid timestamp, and out-of-range diagnostic",
        _malformed,
    ),
    SCENARIO_DUPLICATE: ScenarioEvent(
        "duplicate",
        "Send the same event ID twice",
        _duplicate,
    ),
    SCENARIO_REPLAYED: ScenarioEvent(
        "replayed",
        "Send a replayed event inside the 120-second window",
        _replayed,
    ),
    SCENARIO_STALE: ScenarioEvent(
        "stale",
        "Send a valid delayed event older than 120 seconds",
        _stale,
    ),
}
