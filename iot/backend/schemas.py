from __future__ import annotations

import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PresenceState = Literal["PRESENT", "ABSENT", "UNKNOWN"]
SensorHealth = Literal["HEALTHY", "DEGRADED", "UNAVAILABLE", "UNKNOWN"]


def _validate_uuid(value: str) -> str:
    parsed = UUID(value)
    if str(parsed) != value.lower():
        raise ValueError("event_id must be a canonical UUID string")
    return str(parsed)


def _validate_epoch(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("timestamp must be epoch seconds")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("timestamp must be finite")
    if value < 0:
        raise ValueError("timestamp must be non-negative")
    return value


class IoTBasePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replayed: bool = False


class SensorRegistrationCreate(IoTBasePayload):
    sensor_id: str = Field(min_length=1, max_length=100)
    device_id: str = Field(min_length=1, max_length=100)
    sensor_type: Literal["HLK-LD2410C"]
    firmware_version: str | None = Field(default=None, min_length=1, max_length=100)
    recorded_at: float

    @field_validator("recorded_at", mode="before")
    @classmethod
    def validate_recorded_at(cls, value: object) -> float:
        return _validate_epoch(value)


class PresenceReadingCreate(IoTBasePayload):
    device_id: str = Field(min_length=1, max_length=100)
    sensor_id: str = Field(min_length=1, max_length=100)
    event_id: str
    recorded_at: float
    presence_detected: bool
    presence_state: PresenceState
    moving_distance_cm: int | None = Field(default=None, ge=0, le=1200)
    stationary_distance_cm: int | None = Field(default=None, ge=0, le=1200)
    moving_energy: int | None = Field(default=None, ge=0, le=100)
    stationary_energy: int | None = Field(default=None, ge=0, le=100)
    detection_distance_cm: int | None = Field(default=None, ge=0, le=1200)
    signal_rssi_dbm: int | None = Field(default=None, ge=-127, le=0)
    firmware_version: str | None = Field(default=None, min_length=1, max_length=100)
    uptime_seconds: float | None = Field(default=None, ge=0)

    @field_validator("event_id")
    @classmethod
    def validate_event_id(cls, value: str) -> str:
        return _validate_uuid(value)

    @field_validator("recorded_at", mode="before")
    @classmethod
    def validate_recorded_at(cls, value: object) -> float:
        return _validate_epoch(value)

    @field_validator("uptime_seconds", mode="before")
    @classmethod
    def validate_uptime(cls, value: object) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("uptime_seconds must be a number")
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError("uptime_seconds must be finite and non-negative")
        return value

    @model_validator(mode="after")
    def validate_presence_consistency(self) -> "PresenceReadingCreate":
        if self.presence_state == "PRESENT" and self.presence_detected is not True:
            raise ValueError("PRESENT requires presence_detected=true")
        if self.presence_state == "ABSENT" and self.presence_detected is not False:
            raise ValueError("ABSENT requires presence_detected=false")
        if self.presence_state == "UNKNOWN" and self.presence_detected is not False:
            raise ValueError("UNKNOWN requires presence_detected=false")
        return self


class SensorHeartbeatCreate(IoTBasePayload):
    device_id: str = Field(min_length=1, max_length=100)
    event_id: str
    recorded_at: float
    firmware_version: str | None = Field(default=None, min_length=1, max_length=100)
    uptime_seconds: float | None = Field(default=None, ge=0)
    signal_rssi_dbm: int | None = Field(default=None, ge=-127, le=0)
    sensor_health: SensorHealth

    @field_validator("event_id")
    @classmethod
    def validate_event_id(cls, value: str) -> str:
        return _validate_uuid(value)

    @field_validator("recorded_at", mode="before")
    @classmethod
    def validate_recorded_at(cls, value: object) -> float:
        return _validate_epoch(value)

    @field_validator("uptime_seconds", mode="before")
    @classmethod
    def validate_uptime(cls, value: object) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("uptime_seconds must be a number")
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError("uptime_seconds must be finite and non-negative")
        return value
