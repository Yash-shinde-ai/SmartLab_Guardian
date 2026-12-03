from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping

try:
    from backend.app.core.freshness import (
        FUTURE_CLOCK_SKEW_SECONDS,
        TELEMETRY_FRESH_SECONDS,
    )
except ModuleNotFoundError:
    # Isolated fallback matching backend/app/core/freshness.py when pytest
    # cannot expose that directory as a backend package.
    TELEMETRY_FRESH_SECONDS = 120.0
    FUTURE_CLOCK_SKEW_SECONDS = 300.0


SENSOR_OFFLINE_THRESHOLD_SECONDS = 60.0


class DuplicateEventConflict(ValueError):
    """Raised when an event ID is reused with a conflicting payload."""


def validate_epoch_timestamp(
    recorded_at: float,
    *,
    now_utc: datetime | None = None,
    field_name: str = "recorded_at",
) -> datetime:
    """Parse and validate an ESP32 epoch timestamp, without a legacy fallback."""
    if isinstance(recorded_at, bool) or not isinstance(recorded_at, (int, float)):
        raise ValueError(f"{field_name} must be epoch seconds")
    if not math.isfinite(float(recorded_at)):
        raise ValueError(f"{field_name} must be finite")
    epoch = float(recorded_at)
    if epoch < 0:
        raise ValueError(f"{field_name} must be non-negative")

    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    age = now.timestamp() - epoch
    if age < -FUTURE_CLOCK_SKEW_SECONDS:
        raise ValueError(
            f"{field_name} cannot be more than "
            f"{int(FUTURE_CLOCK_SKEW_SECONDS)} seconds in the future"
        )

    try:
        return datetime.fromtimestamp(epoch, timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError(f"{field_name} is not a valid epoch timestamp") from exc


def is_sensor_event_fresh(
    recorded_at: float,
    *,
    replayed: bool = False,
    now_utc: datetime | None = None,
) -> bool:
    """Return freshness without accepting replayed or excessively old events."""
    if replayed:
        return False
    recorded = validate_epoch_timestamp(recorded_at, now_utc=now_utc)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)
    age = (now - recorded).total_seconds()
    return -FUTURE_CLOCK_SKEW_SECONDS <= age <= TELEMETRY_FRESH_SECONDS


def canonical_event_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a payload for duplicate comparison, ignoring replay metadata."""
    canonical = dict(payload)
    canonical.pop("replayed", None)
    canonical.pop("accepted_at", None)
    canonical.pop("is_fresh", None)
    canonical.pop("sensor_id", None)
    canonical.pop("offline_threshold_seconds", None)
    canonical.pop("heartbeat_fresh", None)
    canonical.pop("last_heartbeat_at", None)
    return canonical


def check_duplicate_event(
    event_id: str,
    payload: Mapping[str, Any],
    stored_events: Mapping[str, Mapping[str, Any]],
) -> str:
    """Return accepted status for duplicates and reject conflicting reuse."""
    existing = stored_events.get(event_id)
    if existing is None:
        return "accepted"
    if canonical_event_payload(existing) == canonical_event_payload(payload):
        return "already_accepted"
    raise DuplicateEventConflict(
        f"event_id {event_id} was already accepted with a conflicting payload"
    )


def is_out_of_range_reading(payload: Mapping[str, Any]) -> bool:
    """Check payload fields that need sensor-specific range validation."""
    integer_ranges = {
        "moving_distance_cm": (0, 1200),
        "stationary_distance_cm": (0, 1200),
        "moving_energy": (0, 100),
        "stationary_energy": (0, 100),
        "detection_distance_cm": (0, 1200),
        "signal_rssi_dbm": (-127, 0),
    }
    for field_name, (minimum, maximum) in integer_ranges.items():
        value = payload.get(field_name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            return True
        if value < minimum or value > maximum:
            return True
    return False
