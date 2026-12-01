import uuid
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.database import SessionLocal
from backend.app.models.models import AdminAccount, AdminLabAssignment, AdminSession, Alert, Device, Lab
from backend.app.services.auth import AuthService

client = TestClient(app)
auth_service = AuthService()


@pytest.fixture
def env():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    lab1_id = f"lab-alt-1-{suffix}"
    lab2_id = f"lab-alt-2-{suffix}"
    dev1_id = f"DEV-1-{suffix}"
    dev2_id = f"DEV-2-{suffix}"

    lab1 = Lab(lab_id=lab1_id, name=f"Alert Lab 1 {suffix}", active=True)
    lab2 = Lab(lab_id=lab2_id, name=f"Alert Lab 2 {suffix}", active=True)
    db.add_all([lab1, lab2])

    dev1 = Device(device_id=dev1_id, pc_number="PC-01", device_name="Workstation 1", lab_name=lab1.name, lab_id=lab1_id)
    dev2 = Device(device_id=dev2_id, pc_number="PC-02", device_name="Workstation 2", lab_name=lab2.name, lab_id=lab2_id)
    db.add_all([dev1, dev2])

    super_account = auth_service.create_account(db, f"super_{suffix}", "SuperSecretPassword123!", "SUPER_ADMIN")
    lab_account = auth_service.create_account(db, f"labadmin_{suffix}", "LabSecretPassword123!", "LAB_ADMIN")
    db.flush()

    assignment = AdminLabAssignment(
        assignment_id=str(uuid.uuid4()),
        admin_id=lab_account.admin_id,
        lab_id=lab1_id,
        active=True,
    )
    db.add(assignment)

    alert1 = Alert(
        alert_id=f"alt-1-{suffix}",
        device_id=dev1_id,
        lab_id=lab1_id,
        title="High CPU Utilization",
        description="CPU reached 95% on PC-01.",
        severity="HIGH",
        category="Resource Usage",
        status="OPEN",
        source="PC Agent",
        created_at=datetime.now(timezone.utc),
    )
    alert2 = Alert(
        alert_id=f"alt-2-{suffix}",
        device_id=dev2_id,
        lab_id=lab2_id,
        title="Unauthorized Access Attempt",
        description="Failed admin credentials on PC-02.",
        severity="CRITICAL",
        category="Security",
        status="OPEN",
        source="Security Agent",
        created_at=datetime.now(timezone.utc),
    )
    db.add_all([alert1, alert2])

    _, super_token = auth_service.create_session(db, super_account, dev1_id)
    _, lab_token = auth_service.create_session(db, lab_account, dev1_id)
    db.commit()

    context = {
        "super_token": super_token,
        "super_username": super_account.username,
        "lab_token": lab_token,
        "lab1_id": lab1_id,
        "lab2_id": lab2_id,
        "dev1_id": dev1_id,
        "dev2_id": dev2_id,
        "alert1_id": alert1.alert_id,
        "alert2_id": alert2.alert_id,
    }

    yield context

    # Teardown
    db.query(Alert).filter(Alert.alert_id.in_([alert1.alert_id, alert2.alert_id])).delete(synchronize_session=False)
    db.query(AdminSession).filter(AdminSession.admin_id.in_([super_account.admin_id, lab_account.admin_id])).delete(synchronize_session=False)
    db.query(AdminLabAssignment).filter(AdminLabAssignment.admin_id == lab_account.admin_id).delete(synchronize_session=False)
    db.query(AdminAccount).filter(AdminAccount.admin_id.in_([super_account.admin_id, lab_account.admin_id])).delete(synchronize_session=False)
    db.query(Device).filter(Device.device_id.in_([dev1_id, dev2_id])).delete(synchronize_session=False)
    db.query(Lab).filter(Lab.lab_id.in_([lab1_id, lab2_id])).delete(synchronize_session=False)
    db.commit()
    db.close()


def test_get_alerts_unauthenticated():
    res = client.get("/api/v1/alerts")
    assert res.status_code == 401


def test_get_alerts_super_admin(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    res = client.get("/api/v1/alerts", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "alerts" in data
    assert "summary" in data
    assert data["summary"]["critical_count"] >= 1
    assert data["summary"]["warning_count"] >= 1
    alert_ids = [a["alert_id"] for a in data["alerts"]]
    assert env["alert1_id"] in alert_ids
    assert env["alert2_id"] in alert_ids


def test_get_alerts_lab_admin_scoping(env):
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    res = client.get("/api/v1/alerts", headers=headers)
    assert res.status_code == 200
    data = res.json()
    alert_ids = [a["alert_id"] for a in data["alerts"]]
    assert env["alert1_id"] in alert_ids
    assert env["alert2_id"] not in alert_ids


def test_get_alerts_filtering_by_severity(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    res = client.get(f"/api/v1/alerts?severity=CRITICAL&lab_id={env['lab2_id']}", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert all(a["severity"] == "CRITICAL" for a in data["alerts"])
    alert_ids = [a["alert_id"] for a in data["alerts"]]
    assert env["alert2_id"] in alert_ids


def test_acknowledge_and_resolve_alert(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    alert_id = env["alert1_id"]

    # 1. Acknowledge
    ack_res = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)
    assert ack_res.status_code == 200
    ack_data = ack_res.json()
    assert ack_data["status"] == "ACKNOWLEDGED"
    assert ack_data["acknowledged_at"] is not None
    assert ack_data["acknowledged_by"] == env["super_username"]

    # 2. Resolve
    res_res = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers=headers)
    assert res_res.status_code == 200
    res_data = res_res.json()
    assert res_data["status"] == "RESOLVED"
    assert res_data["resolved_at"] is not None
    assert res_data["resolved_by"] == env["super_username"]


def test_lab_admin_cannot_acknowledge_other_lab_alert(env):
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    alert_id = env["alert2_id"]

    res = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)
    assert res.status_code == 403


def test_failed_login_creates_security_alert(env):
    event_id = f"test-sec-login-{uuid.uuid4().hex[:8]}"
    device_id = env["dev1_id"]

    # Create access attempt
    client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id})

    # Send invalid credentials
    login_res = client.post(
        "/api/v1/auth/admin/login",
        json={
            "username": env["super_username"],
            "password": "WrongPassword999!",
            "event_id": event_id,
            "device_id": device_id,
        },
    )
    assert login_res.status_code == 401

    # Verify that a CRITICAL Security alert was created
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    alerts_res = client.get(f"/api/v1/alerts?device_id={device_id}&category=Security", headers=headers)
    assert alerts_res.status_code == 200
    alerts = alerts_res.json()["alerts"]
    assert any(a["title"] == "Unauthorized Access Attempt" for a in alerts)
