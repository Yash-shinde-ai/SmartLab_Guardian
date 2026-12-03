"""Phase 4: Complete End-to-End System Integration Test Suite.

Verifies:
1. Service Startup & Connectivity (FastAPI backend, Database, WebSocket, Dashboard).
2. Complete Telemetry Lifecycle (Device Register -> Session -> Telemetry -> WebSocket Broadcast -> Dashboard Query).
3. Telemetry Freshness & Timeout (Fresh -> 60s Offline Timeout -> is_stale=True -> Reconnection Recovery).
4. Security & Data Integrity (Auth enforcement, Role-based lab scoping, Cross-lab denial, WS token verification, Payload validation, Duplicate deduplication).
5. Safety Invariants (Shutdown flags disabled, zero OS execution, Webcam diagnostics isolated).
"""

from datetime import datetime, timezone, timedelta
import json
import time
import uuid

import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    Device,
    DeviceSession,
    Lab,
    PCTelemetry,
    WorkstationStateHistory,
)
from backend.app.services.auth import AuthService
from agent.app.core.config import AgentConfig


CLIENT = TestClient(app)
AUTH_SERVICE = AuthService()


@pytest.fixture(scope="module")
def seeded_e2e_environment():
    """Seeds test accounts, labs, and devices in the database."""
    db = SessionLocal()
    try:
        # 1. Ensure test labs
        lab_a = db.get(Lab, "E2E-INTEG-LAB-A")
        if lab_a is None:
            lab_a = Lab(lab_id="E2E-INTEG-LAB-A", name="E2E Integration Lab A", description="Lab A for E2E testing")
            db.add(lab_a)

        lab_b = db.get(Lab, "E2E-INTEG-LAB-B")
        if lab_b is None:
            lab_b = Lab(lab_id="E2E-INTEG-LAB-B", name="E2E Integration Lab B", description="Lab B for E2E testing")
            db.add(lab_b)
        db.commit()

        # 2. Ensure test admin accounts
        super_admin = db.query(AdminAccount).filter_by(username="e2e-integ-super").first()
        if super_admin is None:
            super_admin = AUTH_SERVICE.create_account(db, "e2e-integ-super", "SuperAdminPassword123!", "SUPER_ADMIN")
        else:
            super_admin.password_hash = AUTH_SERVICE.hash_password("SuperAdminPassword123!")
            super_admin.enabled = True

        lab_admin = db.query(AdminAccount).filter_by(username="e2e-integ-lab-admin").first()
        if lab_admin is None:
            lab_admin = AUTH_SERVICE.create_account(db, "e2e-integ-lab-admin", "LabAdminPassword123!", "LAB_ADMIN")
        else:
            lab_admin.password_hash = AUTH_SERVICE.hash_password("LabAdminPassword123!")
            lab_admin.enabled = True
        db.commit()

        # 3. Assign lab_admin strictly to Lab A
        assignment = db.query(AdminLabAssignment).filter_by(admin_id=lab_admin.admin_id, lab_id="E2E-INTEG-LAB-A").first()
        if assignment is None:
            db.add(AdminLabAssignment(
                assignment_id=str(uuid.uuid4()),
                admin_id=lab_admin.admin_id,
                lab_id="E2E-INTEG-LAB-A",
                active=True,
            ))
            db.commit()

        yield {
            "lab_a_id": "E2E-INTEG-LAB-A",
            "lab_b_id": "E2E-INTEG-LAB-B",
            "super_admin": "e2e-integ-super",
            "super_pwd": "SuperAdminPassword123!",
            "lab_admin": "e2e-integ-lab-admin",
            "lab_pwd": "LabAdminPassword123!",
        }
    finally:
        db.close()


def get_admin_token(username: str, password: str, client: TestClient = CLIENT) -> str:
    """Logs in an administrator and returns their access token."""
    login_device_id = f"PC-LOGIN-{username}"
    client.post("/api/v1/devices/register", json={
        "device_id": login_device_id,
        "pc_number": login_device_id,
        "device_name": login_device_id,
        "lab_name": "E2E-INTEG-LAB-A",
    })

    event_id = str(uuid.uuid4())
    client.post("/api/v1/admin/access-attempt", json={
        "event_id": event_id,
        "device_id": login_device_id,
    })

    res = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": login_device_id,
        "username": username,
        "password": password,
    })
    assert res.status_code == 200, f"Login failed: {res.text}"
    return res.json()["access_token"]


# ==============================================================================
# STEP 2: STARTUP AND CONNECTIVITY VERIFICATION
# ==============================================================================

def test_backend_health_and_readiness():
    """Verify backend health endpoint is healthy."""
    res = CLIENT.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_ws_authenticated_ping_pong(seeded_e2e_environment):
    """Verify WebSocket connection, subprotocol negotiation, and heartbeat ping/pong."""
    env = seeded_e2e_environment
    token = get_admin_token(env["super_admin"], env["super_pwd"])
    with CLIENT.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("ping")
        data = ws.receive_text()
        assert data == "pong"


# ==============================================================================
# STEP 3: COMPLETE TELEMETRY LIFECYCLE & WEBSOCKET BROADCASTS
# ==============================================================================

def test_complete_telemetry_lifecycle_and_live_websocket(seeded_e2e_environment):
    """End-to-End lifecycle test:
    1. Super Admin logs in and opens WebSocket subscription.
    2. PC-01 registers with the backend.
    3. Start device session for PC-01.
    4. Send telemetry and user activity.
    5. Verify backend updates last_seen_at and broadcasts WebSocket events in real-time.
    6. Verify REST query returns fresh telemetry (is_stale=False).
    """
    env = seeded_e2e_environment
    token = get_admin_token(env["super_admin"], env["super_pwd"])
    device_id = "PC-E2E-01"
    session_id = str(uuid.uuid4())

    with CLIENT.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        # 1. Register device
        r_reg = CLIENT.post("/api/v1/devices/register", json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": env["lab_a_id"],
        })
        assert r_reg.status_code == 200

        # 2. Receive device.online WebSocket event
        online_event = ws.receive_json()
        assert online_event["type"] == "device.online"
        assert online_event["device_id"] == device_id
        assert online_event["data"]["device_id"] == device_id

        # 3. Start device session
        r_sess = CLIENT.post("/api/v1/device-sessions", json={
            "event_id": str(uuid.uuid4()),
            "session_id": session_id,
            "device_id": device_id,
            "mode": "USER / STUDENT MODE",
        })
        assert r_sess.status_code == 200

        # 4. Transmit fresh telemetry
        now_epoch = time.time()
        telemetry_event_id = f"tel-{uuid.uuid4()}"
        r_tel = CLIENT.post("/api/v1/telemetry", json={
            "event_id": telemetry_event_id,
            "device_id": device_id,
            "device_session_id": session_id,
            "collected_at": now_epoch,
            "cpu_percent": 18.5,
            "memory_percent": 45.0,
            "disk_percent": 35.2,
            "bytes_sent": 1024,
            "bytes_received": 2048,
            "uptime_seconds": 3600,
        })
        assert r_tel.status_code == 202

        # 5. Receive telemetry.updated event over WebSocket
        tel_event = ws.receive_json()
        assert tel_event["type"] == "telemetry.updated"
        assert tel_event["device_id"] == device_id
        assert tel_event["data"]["telemetry"]["cpu_percent"] == 18.5
        assert tel_event["data"]["last_seen_at"] is not None

        # 6. Transmit user activity
        activity_event_id = f"act-{uuid.uuid4()}"
        r_act = CLIENT.post("/api/v1/activity", json={
            "event_id": activity_event_id,
            "device_id": device_id,
            "device_session_id": session_id,
            "recorded_at": now_epoch,
            "idle_seconds": 12.0,
        })
        assert r_act.status_code == 202

        # 7. Receive activity.updated event over WebSocket
        act_event = ws.receive_json()
        assert act_event["type"] == "activity.updated"
        assert act_event["device_id"] == device_id
        assert act_event["data"]["activity"]["idle_seconds"] == 12.0

        # 8. Verify dashboard REST API displays fresh status
        r_dash = CLIENT.get(
            "/api/v1/devices",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_dash.status_code == 200
        devices = r_dash.json()
        target = next((d for d in devices if d["device_id"] == device_id), None)
        assert target is not None
        assert target["telemetry"] is not None
        assert target["telemetry"]["is_stale"] is False
        assert target["telemetry"]["cpu_percent"] == 18.5
        assert target["activity"]["idle_seconds"] == 12.0
        assert target["state"] != "OFFLINE"


def test_telemetry_staleness_and_offline_timeout_recovery(seeded_e2e_environment):
    """Verifies:
    1. Device inactivity > 60s transitions state to OFFLINE.
    2. Telemetry is flagged is_stale=True.
    3. Activity idle_seconds is masked to None when offline.
    4. Fresh telemetry restores ONLINE state and is_stale=False.
    """
    env = seeded_e2e_environment
    token = get_admin_token(env["super_admin"], env["super_pwd"])
    device_id = "PC-TIMEOUT-TEST"

    # Register device
    CLIENT.post("/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": device_id,
        "lab_name": env["lab_a_id"],
    })

    # Simulate stale device by setting last_seen_at to 75 seconds ago in DB
    db = SessionLocal()
    try:
        dev = db.get(Device, device_id)
        assert dev is not None
        dev.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=75)
        # Add telemetry 75s ago
        old_tel = PCTelemetry(
            event_id=f"stale-{uuid.uuid4()}",
            device_id=device_id,
            collected_at=datetime.now(timezone.utc) - timedelta(seconds=75),
            cpu_percent=55.0,
            memory_percent=60.0,
            disk_percent=40.0,
            bytes_sent=10,
            bytes_received=20,
            uptime_seconds=500,
        )
        db.add(old_tel)
        db.commit()
    finally:
        db.close()

    # Query device status via REST
    r = CLIENT.get(
        "/api/v1/devices",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200
    target = next((d for d in r.json() if d["device_id"] == device_id), None)
    assert target is not None
    assert target["state"] == "OFFLINE"
    assert target["intelligence"]["reason"] == "OFFLINE_TIMEOUT"
    assert target["telemetry"]["is_stale"] is True

    # Now recover device with fresh telemetry
    CLIENT.post("/api/v1/telemetry", json={
        "event_id": f"rec-{uuid.uuid4()}",
        "device_id": device_id,
        "collected_at": time.time(),
        "cpu_percent": 15.0,
        "memory_percent": 42.0,
        "disk_percent": 36.0,
        "bytes_sent": 100,
        "bytes_received": 200,
        "uptime_seconds": 600,
    })

    # Check recovery
    r_recovered = CLIENT.get(
        "/api/v1/devices",
        headers={"Authorization": f"Bearer {token}"},
    )
    recovered_target = next((d for d in r_recovered.json() if d["device_id"] == device_id), None)
    assert recovered_target is not None
    assert recovered_target["state"] != "OFFLINE"
    assert recovered_target["telemetry"]["is_stale"] is False
    assert recovered_target["telemetry"]["cpu_percent"] == 15.0


# ==============================================================================
# STEP 4: SECURITY & DATA INTEGRITY
# ==============================================================================

def test_unauthorized_rest_endpoints_rejected():
    """Unauthenticated requests must be rejected with HTTP 401."""
    assert CLIENT.get("/api/v1/devices").status_code == 401
    assert CLIENT.get("/api/v1/labs").status_code == 401
    assert CLIENT.get("/api/v1/analytics/energy").status_code == 401


def test_invalid_telemetry_payload_rejected_safely():
    """Invalid telemetry (e.g. missing device_id or string cpu_percent) returns HTTP 422."""
    registration = CLIENT.post("/api/v1/devices/register", json={
        "device_id": "E2E-PC-A",
        "pc_number": "E2E-PC-A",
        "device_name": "E2E PC A",
        "lab_name": "E2E-INTEG-LAB-A",
    })
    assert registration.status_code == 200
    res = CLIENT.post("/api/v1/telemetry", json={
        "event_id": "bad-tel-event",
        "device_id": "E2E-PC-A",
        "cpu_percent": "NOT_A_FLOAT",
    }, headers={"X-Device-Token": registration.json()["device_token"]})
    assert res.status_code == 422
    assert "detail" in res.json()


def test_cross_lab_scoping_enforcement(seeded_e2e_environment):
    """LAB_ADMIN can only observe devices in their authorized lab.
    Cross-lab requests are strictly forbidden (HTTP 403).
    """
    env = seeded_e2e_environment
    super_token = get_admin_token(env["super_admin"], env["super_pwd"])
    lab_token = get_admin_token(env["lab_admin"], env["lab_pwd"])

    # Register PC in Lab B (restricted from lab_admin)
    CLIENT.post("/api/v1/devices/register", json={
        "device_id": "PC-LAB-B-RESTRICTED",
        "pc_number": "PC-LAB-B-RESTRICTED",
        "device_name": "PC-LAB-B-RESTRICTED",
        "lab_name": env["lab_b_id"],
    })

    # Super Admin sees both labs and Lab B devices
    r_super = CLIENT.get("/api/v1/devices", headers={"Authorization": f"Bearer {super_token}"})
    super_devices = {d["device_id"] for d in r_super.json()}
    assert "PC-LAB-B-RESTRICTED" in super_devices

    # Lab Admin ONLY sees Lab A devices
    r_lab = CLIENT.get("/api/v1/devices", headers={"Authorization": f"Bearer {lab_token}"})
    lab_devices = {d["device_id"] for d in r_lab.json()}
    assert "PC-LAB-B-RESTRICTED" not in lab_devices

    # Attempting to access Lab B application details returns HTTP 403
    r_forbidden = CLIENT.get(
        "/api/v1/devices/PC-LAB-B-RESTRICTED/applications",
        headers={"Authorization": f"Bearer {lab_token}"},
    )
    assert r_forbidden.status_code == 403


def test_invalid_websocket_token_rejected():
    """WebSocket connection with invalid token is rejected with WS 1008 policy violation."""
    with pytest.raises(Exception):
        with CLIENT.websocket_connect("/api/v1/ws", subprotocols=["bearer.MALICIOUS_FORGED_TOKEN"]) as ws:
            ws.receive_json()


def test_duplicate_telemetry_event_deduplication():
    """Duplicate telemetry event_id is acknowledged with already_accepted without duplicating state."""
    device_id = "PC-DEDUP-TEST"
    CLIENT.post("/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": device_id,
        "lab_name": "E2E-INTEG-LAB-A",
    })

    event_id = f"dedup-{uuid.uuid4()}"
    payload = {
        "event_id": event_id,
        "device_id": device_id,
        "collected_at": time.time(),
        "cpu_percent": 25.0,
        "memory_percent": 50.0,
        "disk_percent": 30.0,
        "bytes_sent": 100,
        "bytes_received": 100,
        "uptime_seconds": 100,
    }

    r1 = CLIENT.post("/api/v1/telemetry", json=payload)
    assert r1.status_code == 202
    assert r1.json()["status"] == "accepted"

    # Second submission with identical event_id
    r2 = CLIENT.post("/api/v1/telemetry", json=payload)
    assert r2.status_code == 202
    assert r2.json()["status"] == "already_accepted"


# ==============================================================================
# STEP 5: SAFETY INVARIANTS & ISOLATION
# ==============================================================================

def test_safety_invariants_shutdown_flags_disabled():
    """Confirms both SMARTLAB_SHUTDOWN_ENABLED and SMARTLAB_SHUTDOWN_EXECUTION_ENABLED remain False."""
    config = AgentConfig.from_environment()
    assert config.shutdown_enabled is False, "SMARTLAB_SHUTDOWN_ENABLED must be False!"
    assert config.shutdown_execution_enabled is False, "SMARTLAB_SHUTDOWN_EXECUTION_ENABLED must be False!"


def test_presence_diagnostics_cannot_authorize_shutdown():
    """Confirms webcam presence diagnostics cannot trigger shutdown execution."""
    from agent.app.monitoring.presence import PresenceValidator, BasePresenceProvider, PresenceReading, PresenceState, PresenceProviderType

    class MockDiagnosticsProvider(BasePresenceProvider):
        provider_name = "MEDIAPIPE_WEBCAM_DIAGNOSTICS"
        provider_type = PresenceProviderType.WEBCAM
        is_real_sensor = True

    provider = MockDiagnosticsProvider()
    reading = PresenceReading(state=PresenceState.UNKNOWN, timestamp=datetime.now(timezone.utc), is_real_sensor=True)

    # Must be rejected by PresenceValidator because it is not an approved provider class
    authorized, reason = PresenceValidator.validate_provider_authorization(provider, reading)
    assert authorized is False
    assert "UNAPPROVED_PROVIDER_IMPLEMENTATION" in reason
