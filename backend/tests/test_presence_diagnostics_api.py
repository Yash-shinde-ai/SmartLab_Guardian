"""Tests for Phase 3 Presence Diagnostics API endpoints.

Verifies:
1. POST /api/v1/diagnostics/presence accepts ephemeral report for registered device.
2. POST /api/v1/diagnostics/presence returns 404 for unregistered device.
3. GET /api/v1/diagnostics/presence requires authentication (401).
4. GET /api/v1/diagnostics/presence enforces laboratory access scoping (403 for unauthorized lab admin).
5. GET /api/v1/diagnostics/presence returns full diagnostics metadata and uncalibrated score description.
6. Staleness: results older than 30s return status=UNKNOWN and is_stale=True.
7. Safety invariant: controls_shutdown is always False and experimental disclaimer is returned.
"""

from datetime import datetime, timezone, timedelta
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import Device, Lab
from backend.app.services.presence_diagnostics import (
    clear_diagnostics_cache_for_test,
    record_diagnostics_report,
)
from backend.app.schemas.presence_diagnostics import PresenceDiagnosticsReport
from backend.tests.test_energy_analytics import create_admin_session


@pytest.fixture(autouse=True)
def cleanup_cache():
    clear_diagnostics_cache_for_test()
    yield
    clear_diagnostics_cache_for_test()


def test_presence_diagnostics_post_and_get():
    client = TestClient(app)
    lab_id = f"DIAG-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-DIAG-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name="Diagnostics Lab"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-01",
            device_name="Diagnostics Workstation",
            lab_id=lab_id,
            lab_name="Diagnostics Lab",
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()
        admin, token = create_admin_session(db, f"diag-super-{uuid4().hex[:4]}", "SUPER_ADMIN", [])

    # 1. Post diagnostics report
    now = datetime.now(timezone.utc)
    report_payload = {
        "device_id": dev_id,
        "status": "PRESENT",
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "detector_name": "MediaPipe BlazePose Person Detector",
        "model_version": "person_detection_mediapipe_2023mar.onnx (2023mar)",
        "inference_latency_ms": 78.5,
        "detection_count": 1,
        "confidence_score": 0.742,
        "error_code": None,
        "diagnostics_note": "Person detected (1 bounding box). Uncalibrated detector score: 0.74.",
        "camera_available": True,
        "controls_shutdown": False,
    }

    res_post = client.post("/api/v1/diagnostics/presence", json=report_payload)
    assert res_post.status_code == 202
    assert res_post.json()["status"] == "accepted"

    # 2. Get diagnostics report as authorized admin
    headers = {"Authorization": f"Bearer {token}"}
    res_get = client.get(f"/api/v1/diagnostics/presence?device_id={dev_id}", headers=headers)
    assert res_get.status_code == 200
    data = res_get.json()

    assert data["device_id"] == dev_id
    assert data["status"] == "PRESENT"
    assert data["detection_count"] == 1
    assert data["confidence_score"] == 0.742
    assert "Uncalibrated detector output score" in data["confidence_description"]
    assert data["inference_latency_ms"] == 78.5
    assert data["camera_available"] is True
    assert data["is_stale"] is False
    assert data["controls_shutdown"] is False
    assert "EXPERIMENTAL DIAGNOSTICS ONLY" in data["disclaimer"]


def test_presence_diagnostics_unregistered_device_404():
    client = TestClient(app)
    fake_dev = "PC-NONEXISTENT-999"
    now = datetime.now(timezone.utc)
    report_payload = {
        "device_id": fake_dev,
        "status": "PRESENT",
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "detector_name": "MediaPipe BlazePose Person Detector",
        "detection_count": 1,
        "confidence_score": 0.8,
        "camera_available": True,
    }
    res = client.post("/api/v1/diagnostics/presence", json=report_payload)
    assert res.status_code == 404
    assert "not registered" in res.json()["detail"].lower()


def test_presence_diagnostics_unauthenticated_and_lab_scoping():
    client = TestClient(app)
    lab_allowed = f"LAB-A-{uuid4().hex[:6]}"
    lab_forbidden = f"LAB-B-{uuid4().hex[:6]}"
    dev_forbidden = f"PC-FORBIDDEN-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_allowed, name="Lab Allowed"))
        db.add(Lab(lab_id=lab_forbidden, name="Lab Forbidden"))
        db.add(Device(
            device_id=dev_forbidden,
            pc_number="PC-FORBIDDEN-01",
            device_name="Forbidden PC",
            lab_id=lab_forbidden,
            lab_name="Lab Forbidden",
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()
        # Admin scoped ONLY to lab_allowed
        admin, token = create_admin_session(db, f"scoped-{uuid4().hex[:4]}", "LAB_ADMIN", [lab_allowed])

    # Unauthenticated -> 401
    res_no_auth = client.get(f"/api/v1/diagnostics/presence?device_id={dev_forbidden}")
    assert res_no_auth.status_code == 401

    # Unauthorized lab access -> 403
    headers = {"Authorization": f"Bearer {token}"}
    res_forbidden = client.get(f"/api/v1/diagnostics/presence?device_id={dev_forbidden}", headers=headers)
    assert res_forbidden.status_code == 403
    assert "denied" in res_forbidden.json()["detail"].lower()


def test_presence_diagnostics_stale_result_handling():
    client = TestClient(app)
    lab_id = f"STALE-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-STALE-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name="Stale Lab"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-STALE-01",
            device_name="Stale PC",
            lab_id=lab_id,
            lab_name="Stale Lab",
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()
        admin, token = create_admin_session(db, f"stale-super-{uuid4().hex[:4]}", "SUPER_ADMIN", [])

    # Post an old report from 45 seconds ago
    old_ts = datetime.now(timezone.utc) - timedelta(seconds=45)
    report = PresenceDiagnosticsReport(
        device_id=dev_id,
        status="PRESENT",
        timestamp=old_ts,
        detector_name="MediaPipe BlazePose Person Detector",
        detection_count=1,
        confidence_score=0.88,
        camera_available=True,
    )
    record_diagnostics_report(report)

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(f"/api/v1/diagnostics/presence?device_id={dev_id}", headers=headers)
    assert res.status_code == 200
    data = res.json()

    # Stale result must fail closed to UNKNOWN
    assert data["status"] == "UNKNOWN"
    assert data["is_stale"] is True
    assert data["error_code"] == "STALE_RESULT"
    assert data["last_updated_seconds_ago"] >= 45.0


def test_presence_diagnostics_rejects_image_payloads_and_malformed_data():
    """Security & Validation Requirement:
    - Extra fields (e.g. frame/image/video bytes) are strictly forbidden (422).
    - Invalid status strings are rejected (422).
    - Attempts to set controls_shutdown=True are rejected (422).
    - Negative counts or latency, or confidence > 1.0 are rejected (422).
    """
    client = TestClient(app)
    lab_id = f"VAL-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-VAL-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name="Validation Lab"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-VAL-01",
            device_name="Validation PC",
            lab_id=lab_id,
            lab_name="Validation Lab",
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()

    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Image payload rejection (frame data forbidden)
    payload_with_frame = {
        "device_id": dev_id,
        "status": "PRESENT",
        "timestamp": now_iso,
        "frame": "base64_raw_image_data_here",
    }
    res_img = client.post("/api/v1/diagnostics/presence", json=payload_with_frame)
    assert res_img.status_code == 422

    # 2. Invalid status rejection
    payload_bad_status = {
        "device_id": dev_id,
        "status": "NOT_A_VALID_STATUS",
        "timestamp": now_iso,
    }
    res_status = client.post("/api/v1/diagnostics/presence", json=payload_bad_status)
    assert res_status.status_code == 422

    # 3. Attempt to hijack controls_shutdown rejected
    payload_bad_shutdown = {
        "device_id": dev_id,
        "status": "NO_PERSON_DETECTED",
        "timestamp": now_iso,
        "controls_shutdown": True,
    }
    res_shutdown = client.post("/api/v1/diagnostics/presence", json=payload_bad_shutdown)
    assert res_shutdown.status_code == 422

    # 4. Confidence score > 1.0 rejected
    payload_bad_conf = {
        "device_id": dev_id,
        "status": "PRESENT",
        "timestamp": now_iso,
        "confidence_score": 1.5,
    }
    res_conf = client.post("/api/v1/diagnostics/presence", json=payload_bad_conf)
    assert res_conf.status_code == 422

    # 5. Extra fields like event_id rejected due to extra="forbid"
    payload_extra_event_id = {
        "device_id": dev_id,
        "status": "PRESENT",
        "timestamp": now_iso,
        "event_id": str(uuid4()),
    }
    res_event_id = client.post("/api/v1/diagnostics/presence", json=payload_extra_event_id)
    assert res_event_id.status_code == 422
    assert any(err["loc"][-1] == "event_id" for err in res_event_id.json()["detail"])

    # 6. Compliant agent payload matching documented schema accepted
    compliant_payload = {
        "device_id": dev_id,
        "status": "UNKNOWN",
        "timestamp": now_iso,
        "detector_name": "MediaPipe BlazePose Person Detector",
        "model_version": "person_detection_mediapipe_2023mar.onnx (2023mar)",
        "inference_latency_ms": None,
        "detection_count": 0,
        "confidence_score": None,
        "error_code": "DISABLED",
        "diagnostics_note": "Webcam presence diagnostics is disabled by configuration.",
        "camera_available": False,
        "controls_shutdown": False,
    }
    res_compliant = client.post("/api/v1/diagnostics/presence", json=compliant_payload)
    assert res_compliant.status_code == 202
    assert res_compliant.json()["status"] == "accepted"


def test_presence_diagnostics_out_of_order_and_last_conclusive_tracking():
    """Requirement:
    - Out-of-order timestamp reports are safely discarded.
    - Last conclusive successful observation is preserved when subsequent reports are UNKNOWN or stale.
    """
    client = TestClient(app)
    lab_id = f"ORDER-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-ORDER-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name="Order Lab"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-ORDER-01",
            device_name="Order PC",
            lab_id=lab_id,
            lab_name="Order Lab",
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()
        admin, token = create_admin_session(db, f"order-super-{uuid4().hex[:4]}", "SUPER_ADMIN", [])

    base_time = datetime.now(timezone.utc) - timedelta(seconds=20)
    newer_time = base_time + timedelta(seconds=10)
    older_time = base_time - timedelta(seconds=10)

    # 1. Post newer report: PRESENT
    res1 = client.post("/api/v1/diagnostics/presence", json={
        "device_id": dev_id,
        "status": "PRESENT",
        "timestamp": newer_time.isoformat(),
        "detection_count": 1,
        "confidence_score": 0.85,
    })
    assert res1.status_code == 202

    # 2. Post older out-of-order report: NO_PERSON_DETECTED at older_time
    res2 = client.post("/api/v1/diagnostics/presence", json={
        "device_id": dev_id,
        "status": "NO_PERSON_DETECTED",
        "timestamp": older_time.isoformat(),
        "detection_count": 0,
    })
    assert res2.status_code == 202

    # 3. Verify GET returns newer report (PRESENT, not overwritten by older out-of-order report)
    headers = {"Authorization": f"Bearer {token}"}
    res_get = client.get(f"/api/v1/diagnostics/presence?device_id={dev_id}", headers=headers)
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["status"] == "PRESENT"
    assert data["detection_count"] == 1
    assert data["confidence_score"] == 0.85
    assert data["monitoring_enabled"] is True
    assert data["last_successful_status"] == "PRESENT"

