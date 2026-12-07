"""Service for managing ephemeral presence diagnostics metadata.

SmartLab Guardian - Phase 3: Diagnostics-Only Presence Evaluation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..api.auth import require_lab_access
from ..models.models import Device
from ..schemas.presence_diagnostics import (
    PresenceDiagnosticsReport,
    PresenceDiagnosticsResponse,
)

# In-memory ephemeral storage for latest diagnostics report per device
# Zero frame data, metadata only
_device_diagnostics: Dict[str, PresenceDiagnosticsReport] = {}
_last_successful_observations: Dict[str, tuple[datetime, str]] = {}


def record_diagnostics_report(report: PresenceDiagnosticsReport) -> None:
    """Stores the latest presence diagnostics report for a device in memory safely handling ordering."""
    report_ts = report.timestamp.replace(tzinfo=timezone.utc) if report.timestamp.tzinfo is None else report.timestamp

    # Reject out-of-order reports
    existing = _device_diagnostics.get(report.device_id)
    if existing is not None:
        existing_ts = existing.timestamp.replace(tzinfo=timezone.utc) if existing.timestamp.tzinfo is None else existing.timestamp
        if report_ts < existing_ts:
            return

    # Track last successful observation (when status is a conclusive observation)
    if report.status in ("PRESENT", "NO_PERSON_DETECTED"):
        _last_successful_observations[report.device_id] = (report_ts, report.status)

    _device_diagnostics[report.device_id] = report


def get_device_presence_diagnostics(
    device_id: str,
    db: Session,
    session: any,
) -> PresenceDiagnosticsResponse:
    """Retrieves the latest presence diagnostics for a device with lab authorization check."""
    device = db.get(Device, device_id)
    if device is None or device.decommissioned_at is not None:
        raise HTTPException(status_code=404, detail="Device not found")

    # Lab scoping enforcement
    require_lab_access(
        session,
        device.lab_id or device.lab_name,
        db,
        resource_type="PRESENCE_DIAGNOSTICS",
        resource_id=device_id,
    )

    now = datetime.now(timezone.utc)
    report = _device_diagnostics.get(device_id)
    last_succ = _last_successful_observations.get(device_id)

    if report is None:
        return PresenceDiagnosticsResponse(
            device_id=device.device_id,
            pc_number=device.pc_number,
            lab_id=device.lab_id,
            lab_name=device.lab_name,
            status="UNKNOWN",
            monitoring_enabled=False,
            timestamp=now,
            detector_name="MediaPipe BlazePose Person Detector",
            model_version="person_detection_mediapipe_2023mar.onnx (2023mar)",
            inference_latency_ms=None,
            detection_count=0,
            confidence_score=None,
            error_code="NO_DIAGNOSTICS_REPORTED",
            diagnostics_note="No webcam presence diagnostics have been reported for this workstation yet. Provider may be disabled.",
            camera_available=False,
            is_stale=True,
            last_updated_seconds_ago=0.0,
            last_successful_observation_at=None,
            last_successful_status=None,
            controls_shutdown=False,
        )

    # Compute staleness
    report_ts = report.timestamp
    if report_ts.tzinfo is None:
        report_ts = report_ts.replace(tzinfo=timezone.utc)

    seconds_ago = max(0.0, (now - report_ts).total_seconds())
    is_stale = seconds_ago > 30.0

    status = report.status
    error_code = report.error_code
    diagnostics_note = report.diagnostics_note
    monitoring_enabled = report.error_code != "DISABLED"

    if is_stale:
        status = "UNKNOWN"
        error_code = "STALE_RESULT"
        diagnostics_note = f"Diagnostics report is stale ({int(seconds_ago)}s old > 30s threshold). Camera may be inactive."

    return PresenceDiagnosticsResponse(
        device_id=device.device_id,
        pc_number=device.pc_number,
        lab_id=device.lab_id,
        lab_name=device.lab_name,
        status=status,
        monitoring_enabled=monitoring_enabled,
        timestamp=report_ts,
        detector_name=report.detector_name,
        model_version=report.model_version,
        inference_latency_ms=report.inference_latency_ms,
        detection_count=report.detection_count,
        confidence_score=report.confidence_score,
        error_code=error_code,
        diagnostics_note=diagnostics_note,
        camera_available=report.camera_available,
        is_stale=is_stale,
        last_updated_seconds_ago=round(seconds_ago, 1),
        last_successful_observation_at=last_succ[0] if last_succ else None,
        last_successful_status=last_succ[1] if last_succ else None,
        controls_shutdown=False,
    )


def clear_diagnostics_cache_for_test() -> None:
    """Helper for deterministic testing."""
    _device_diagnostics.clear()
    _last_successful_observations.clear()
