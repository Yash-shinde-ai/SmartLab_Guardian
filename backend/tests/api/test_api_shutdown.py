import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.database import SessionLocal
from backend.app.models.models import Device, Lab, ShutdownEvent
from datetime import datetime, timezone
import uuid

@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def test_data(db, monkeypatch):
    lab_id = f"LAB-{uuid.uuid4()}"
    device_id = f"PC-{uuid.uuid4()}"
    
    lab = Lab(lab_id=lab_id, name=lab_id)
    device = Device(device_id=device_id, pc_number="PC-1", device_name="PC-1", lab_name=lab_id, lab_id=lab_id)
    
    db.add(lab)
    db.add(device)
    db.commit()

    enrollment_key = "test-shutdown-enrollment-key-6f4a2d8c"
    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", enrollment_key)
    with TestClient(app) as registration_client:
        registration = registration_client.post(
            "/api/v1/devices/register",
            headers={"X-Enrollment-Key": enrollment_key},
            json={
                "device_id": device_id,
                "pc_number": "PC-1",
                "device_name": "PC-1",
                "lab_name": lab_id,
            },
        )
    assert registration.status_code == 200
    return {
        "lab_id": lab_id,
        "device_id": device_id,
        "device_token": registration.json()["device_token"],
    }

# Assuming tests mock the require_session or similar auth, 
# for brevity here we'll just check if endpoints exist and return 401 if unauthorized
# or 422 if invalid, or we can mock auth.

def test_shutdown_routes_require_device_auth_and_accept_valid_token(db, client, test_data):
    from datetime import time, timedelta
    from backend.app.models.models import AdminAccount, DeviceSession, MonitoringPolicy
    from backend.app.services.auth import AuthService

    forged_payload = {
        "event_id": str(uuid.uuid4()),
        "device_id": test_data["device_id"],
        "candidate_at": datetime.now(timezone.utc).isoformat(),
        "status": "COMPLETED",
        "reason": "forged",
    }
    assert client.post("/api/v1/shutdown-events", json=forged_payload).status_code == 401

    session_id = str(uuid.uuid4())
    db.add(DeviceSession(
        session_id=session_id,
        device_id=test_data["device_id"],
        mode="USER",
        started_at=datetime.now(timezone.utc) - timedelta(minutes=20),
        status="active",
    ))
    username = "shutdown-policy-admin"
    account = db.query(AdminAccount).filter_by(username=username).first()
    if account is None:
        account = AuthService().create_account(db, username, "correct horse battery staple admin", "SUPER_ADMIN")
    policy = MonitoringPolicy(
        policy_id=str(uuid.uuid4()),
        lab_id=test_data["lab_id"],
        policy_name="Valid Window Policy",
        version=1,
        effective_from=datetime.now(timezone.utc) - timedelta(minutes=5),
        idle_threshold_seconds=300,
        warning_duration_seconds=30,
        protected_workloads="",
        allowed_shutdown_start=time(0, 0),
        allowed_shutdown_end=time(23, 59, 59),
        created_by=account.admin_id,
    )
    db.add(policy)
    db.commit()

    # Forged direct COMPLETED transition must be rejected even with a valid token
    forged_response = client.post(
        "/api/v1/shutdown-events",
        json={**forged_payload, "device_session_id": session_id, "policy_id": policy.policy_id, "policy_version": 1},
        headers={"X-Device-Token": test_data["device_token"]},
    )
    assert forged_response.status_code == 409

    valid_payload = {
        "event_id": str(uuid.uuid4()),
        "device_id": test_data["device_id"],
        "device_session_id": session_id,
        "candidate_at": datetime.now(timezone.utc).isoformat(),
        "status": "CANDIDATE",
        "reason": "LONG_IDLE",
        "policy_id": policy.policy_id,
        "policy_version": 1,
    }
    response = client.post(
        "/api/v1/shutdown-events",
        json=valid_payload,
        headers={"X-Device-Token": test_data["device_token"]},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "CANDIDATE"

    agent_route = client.post(f"/api/v1/agent/{test_data['device_id']}/shutdown", json=forged_payload)
    assert agent_route.status_code == 401


def test_get_shutdown_status_unauthorized(client, test_data):
    # Without auth token, should return 401
    response = client.get(f"/api/v1/devices/{test_data['device_id']}/shutdown-status")
    assert response.status_code == 401


def test_cancel_shutdown_unauthorized(client, test_data):
    response = client.post(f"/api/v1/devices/{test_data['device_id']}/shutdown/cancel", json={"reason": "Test"})
    assert response.status_code == 401

def test_list_shutdown_events_unauthorized(client, test_data):
    response = client.get(f"/api/v1/devices/{test_data['device_id']}/shutdown-events")
    assert response.status_code == 401


def test_get_shutdown_status_reports_remaining_seconds(db, client):
    from backend.app.services.auth import AuthService
    from backend.app.models.models import AdminAccount, MonitoringPolicy
    from datetime import timedelta

    username = "shutdown-status-admin"
    password = "correct horse battery staple admin"
    if db.query(AdminAccount).filter_by(username=username).first() is None:
        AuthService().create_account(db, username, password, "SUPER_ADMIN")
        db.commit()

    lab_id = f"LAB-{uuid.uuid4()}"
    device_id = f"PC-{uuid.uuid4()}"
    db.add(Lab(lab_id=lab_id, name=lab_id))
    db.add(Device(device_id=device_id, pc_number=device_id, device_name=device_id, lab_name=lab_id, lab_id=lab_id))
    db.commit()

    policy = MonitoringPolicy(
        policy_id=str(uuid.uuid4()),
        lab_id=lab_id,
        policy_name="Shutdown Policy",
        version=1,
        effective_from=datetime.now(timezone.utc),
        idle_threshold_seconds=300,
        warning_duration_seconds=45,
        protected_workloads="",
        created_by=db.query(AdminAccount).filter_by(username=username).one().admin_id,
    )
    db.add(policy)
    db.commit()

    event_id = str(uuid.uuid4())
    db.add(ShutdownEvent(
        event_id=event_id,
        device_id=device_id,
        candidate_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        warning_started_at=datetime.now(timezone.utc) - timedelta(seconds=20),
        countdown_started_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        status="COUNTDOWN",
        reason="LONG_IDLE",
        policy_id=policy.policy_id,
        policy_version=1,
    ))
    db.commit()

    event_id = str(uuid.uuid4())
    access_attempt = client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id})
    assert access_attempt.status_code == 200
    login = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": device_id,
        "username": username,
        "password": password,
    })
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    response = client.get(f"/api/v1/devices/{device_id}/shutdown-status", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "COUNTDOWN"
    assert payload["remaining_seconds"] is not None
    assert 0 <= payload["remaining_seconds"] <= 45
