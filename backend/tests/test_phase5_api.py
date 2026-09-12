import uuid
from datetime import datetime, timedelta, timezone

from backend.tests.test_api import request
from backend.app.core.database import SessionLocal
from backend.app.models.models import AdminAccount
from backend.app.services.auth import AuthService


def _token(username="phase3-super", password="correct horse battery staple super"):
    if username == "phase5-student":
        with SessionLocal() as db:
            if db.query(AdminAccount).filter_by(username=username).first() is None:
                AuthService().create_account(db, username, password, "STUDENT")
                db.commit()
    registration = request("POST", "/api/v1/devices/register", json={
        "device_id": "TEST-PC", "pc_number": "TEST-PC", "device_name": "Test PC", "lab_name": "TEST-LAB",
    })
    assert registration.status_code == 200
    event_id = str(uuid.uuid4())
    assert request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "TEST-PC"}).status_code == 200
    response = request("POST", "/api/v1/auth/admin/login", json={"event_id": event_id, "device_id": "TEST-PC", "username": username, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_schedule_policy_override_and_decision_apis():
    token = _token()
    headers = {"Authorization": f"Bearer {token}"}
    schedule = request("POST", "/api/v1/labs/TEST-LAB/schedules", headers=headers, json={
        "lab_id": "TEST-LAB", "schedule_name": "Python Practical", "weekday": 4,
        "start_time": "14:00:00", "end_time": "17:00:00", "enabled": True,
    })
    assert schedule.status_code == 200
    schedule_id = schedule.json()["schedule_id"]
    assert request("GET", "/api/v1/labs/TEST-LAB/schedules", headers=headers).status_code == 200
    assert request("PUT", f"/api/v1/schedules/{schedule_id}", headers=headers, json={
        "lab_id": "TEST-LAB", "schedule_name": "Updated Practical", "weekday": 4,
        "start_time": "14:00:00", "end_time": "17:00:00", "enabled": True,
    }).status_code == 200
    policy = request("POST", "/api/v1/policies", headers=headers, json={
        "policy_name": "Default Lab Policy", "effective_from": datetime.now(timezone.utc).isoformat(),
        "idle_threshold_seconds": 1800, "protected_workloads": ["python.exe"],
    })
    assert policy.status_code == 200
    override = request("POST", "/api/v1/devices/TEST-PC/overrides", headers=headers, json={
        "reason": "Machine learning training", "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    })
    assert override.status_code == 200
    override_id = override.json()["override_id"]
    assert request("DELETE", f"/api/v1/overrides/{override_id}", headers=headers).json() == {"status": "CANCELLED"}
    event = {"event_id": str(uuid.uuid4()), "device_id": "TEST-PC", "state": "LIKELY_UNUSED", "decision": "SHUTDOWN_CANDIDATE", "reason": "absent+idle+low_resource+post_schedule", "recorded_at": datetime.now(timezone.utc).isoformat()}
    assert request("POST", "/api/v1/decisions", json=event).json() == {"status": "accepted"}
    assert request("POST", "/api/v1/decisions", json=event).json() == {"status": "already_accepted"}
    assert request("GET", "/api/v1/devices/TEST-PC/state", headers=headers).json()["state"] == "LIKELY_UNUSED"


def test_student_cannot_manage_overrides():
    token = _token("phase5-student", "phase five student password")
    response = request("POST", "/api/v1/devices/TEST-PC/overrides", headers={"Authorization": f"Bearer {token}"}, json={
        "reason": "Not authorized", "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    })
    assert response.status_code == 403


def test_override_accepts_timezone_naive_expiry():
    token = _token()
    headers = {"Authorization": f"Bearer {token}"}
    response = request("POST", "/api/v1/devices/TEST-PC/overrides", headers=headers, json={
        "reason": "Naive datetime compatibility",
        "expires_at": (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)).isoformat(),
    })
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ACTIVE"