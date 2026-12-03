# Phase A only: routes use in-memory storage.
# Phase B will replace these dictionaries with an injected repository and
# register this isolated router in backend/app/main.py.

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, status

from .schemas import PresenceReadingCreate, SensorHeartbeatCreate, SensorRegistrationCreate
from .validation import (
    SENSOR_OFFLINE_THRESHOLD_SECONDS,
    DuplicateEventConflict,
    check_duplicate_event,
    is_out_of_range_reading,
    is_sensor_event_fresh,
    validate_epoch_timestamp,
)


router = APIRouter(prefix="/api/v1/iot", tags=["iot"])

_sensors: dict[str, dict[str, Any]] = {}
_presence_readings: dict[str, dict[str, Any]] = {}
_heartbeats: dict[str, dict[str, Any]] = {}
_latest_reading_by_device: dict[str, tuple[float, dict[str, Any]]] = {}
_latest_heartbeat_by_sensor: dict[str, dict[str, Any]] = {}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _accepted_payload(payload: dict[str, Any], *, event_id: str | None = None) -> dict[str, str]:
    if event_id is not None:
        return {"status": "already_accepted", "event_id": event_id}
    return {"status": "accepted"}


def _validate_future_or_timestamp(payload: dict[str, Any]) -> datetime:
    try:
        return validate_epoch_timestamp(payload["recorded_at"])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.post("/sensors/register", status_code=200)
def register_sensor(payload: SensorRegistrationCreate) -> dict[str, str]:
    data = payload.model_dump(mode="json")
    _validate_future_or_timestamp(data)
    existing = _sensors.get(payload.sensor_id)
    if existing is not None:
        existing_identity = {
            key: existing[key]
            for key in ("sensor_id", "device_id", "sensor_type", "firmware_version")
            if key in existing
        }
        incoming_identity = {
            key: data[key]
            for key in ("sensor_id", "device_id", "sensor_type", "firmware_version")
            if key in data
        }
        if existing_identity != incoming_identity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="sensor_id is registered with conflicting sensor metadata",
            )
        return {"status": "already_accepted", "sensor_id": payload.sensor_id}

    data["registered_at"] = _utc_now().isoformat()
    data["is_fresh"] = False
    data["offline_threshold_seconds"] = SENSOR_OFFLINE_THRESHOLD_SECONDS
    _sensors[payload.sensor_id] = data
    return {"status": "accepted", "sensor_id": payload.sensor_id}


@router.post("/presence-readings", status_code=202)
def receive_presence_reading(payload: PresenceReadingCreate) -> dict[str, str]:
    data = payload.model_dump(mode="json")
    _validate_future_or_timestamp(data)
    if is_out_of_range_reading(data):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="One or more engineering diagnostics are outside the allowed range",
        )
    if payload.sensor_id not in _sensors:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor is not registered")
    sensor = _sensors[payload.sensor_id]
    if sensor["device_id"] != payload.device_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="sensor_id is registered to a different device_id",
        )

    try:
        duplicate_status = check_duplicate_event(payload.event_id, data, _presence_readings)
    except DuplicateEventConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if duplicate_status == "already_accepted":
        return _accepted_payload(data, event_id=payload.event_id)

    data["is_fresh"] = is_sensor_event_fresh(
        payload.recorded_at,
        replayed=payload.replayed,
    )
    data["accepted_at"] = _utc_now().isoformat()
    _presence_readings[payload.event_id] = data

    latest = _latest_reading_by_device.get(payload.device_id)
    if latest is None or payload.recorded_at >= latest[0]:
        if data["is_fresh"] and not payload.replayed:
            _latest_reading_by_device[payload.device_id] = (payload.recorded_at, data)

    return _accepted_payload(data)


@router.post("/sensors/{sensor_id}/heartbeat", status_code=202)
def receive_sensor_heartbeat(sensor_id: str, payload: SensorHeartbeatCreate) -> dict[str, str]:
    data = payload.model_dump(mode="json")
    _validate_future_or_timestamp(data)
    if sensor_id not in _sensors:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor is not registered")
    sensor = _sensors[sensor_id]
    if sensor["device_id"] != payload.device_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="sensor_id is registered to a different device_id",
        )

    try:
        duplicate_status = check_duplicate_event(payload.event_id, data, _heartbeats)
    except DuplicateEventConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if duplicate_status == "already_accepted":
        return _accepted_payload(data, event_id=payload.event_id)

    data["sensor_id"] = sensor_id
    data["accepted_at"] = _utc_now().isoformat()
    data["is_fresh"] = not payload.replayed and is_sensor_event_fresh(
        payload.recorded_at,
        replayed=payload.replayed,
    )
    _heartbeats[payload.event_id] = data
    latest = _latest_heartbeat_by_sensor.get(sensor_id)
    if latest is None or payload.recorded_at >= latest["recorded_at"]:
        if not payload.replayed:
            _latest_heartbeat_by_sensor[sensor_id] = data
    sensor["last_heartbeat_at"] = data["recorded_at"]
    sensor["heartbeat_fresh"] = data["is_fresh"]
    return _accepted_payload(data)
