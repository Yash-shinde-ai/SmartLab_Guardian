"""Development/test-only end-to-end verification fixture and checks."""

import time
import uuid
import os

from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminAccount, AdminLabAssignment, Lab
from backend.app.services.auth import AuthService


CLIENT = TestClient(app)
AUTH = AuthService()
E2E_DEVICE_TOKENS: dict[str, str] = {}


def _seed_development_fixture() -> None:
    with SessionLocal() as db:
        accounts = {
            "e2e-super": ("e2e-super development password", "SUPER_ADMIN"),
            "e2e-lab-a": ("e2e-lab-a development password", "LAB_ADMIN"),
            "e2e-disabled": ("e2e-disabled development password", "LAB_ADMIN"),
        }
        for username, (password, role) in accounts.items():
            if db.query(AdminAccount).filter_by(username=username).first() is None:
                AUTH.create_account(db, username, password, role)
        for lab_id in ("E2E-LAB-A", "E2E-LAB-B"):
            if db.get(Lab, lab_id) is None:
                db.add(Lab(lab_id=lab_id, name=lab_id))
        db.commit()
        lab_admin = db.query(AdminAccount).filter_by(username="e2e-lab-a").one()
        if db.query(AdminLabAssignment).filter_by(admin_id=lab_admin.admin_id, lab_id="E2E-LAB-A").first() is None:
            db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=lab_admin.admin_id, lab_id="E2E-LAB-A", active=True))
        db.commit()

    for device_id, lab_name in (("E2E-PC-A", "E2E-LAB-A"), ("E2E-PC-B", "E2E-LAB-B"), ("E2E-LOGIN", "E2E-LAB-A")):
        registration = CLIENT.post("/api/v1/devices/register", json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": lab_name,
        }, headers={
            "X-Enrollment-Key": os.environ["SMARTLAB_DEVICE_ENROLLMENT_KEY"],
        })
        assert registration.status_code == 200
        E2E_DEVICE_TOKENS[device_id] = registration.json()["device_token"]


def _login(username: str, password: str, device_id: str = "E2E-LOGIN") -> str:
    event_id = str(uuid.uuid4())
    token = E2E_DEVICE_TOKENS.get(device_id)
    headers = {"X-Device-Token": token} if token else None
    assert CLIENT.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id}, headers=headers).status_code == 200
    response = CLIENT.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": device_id,
        "username": username,
        "password": password,
    })
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def setup_module() -> None:
    _seed_development_fixture()
    device_headers = {"X-Device-Token": E2E_DEVICE_TOKENS["E2E-PC-A"]}
    telemetry = CLIENT.post("/api/v1/telemetry", json={
        "event_id": "e2e-telemetry-a",
        "device_id": "E2E-PC-A",
        "collected_at": time.time(),
        "cpu_percent": 21.0,
        "memory_percent": 42.0,
        "disk_percent": 33.0,
        "bytes_sent": 1,
        "bytes_received": 2,
        "uptime_seconds": 100,
    }, headers=device_headers)
    assert telemetry.status_code == 202
    session_id = str(uuid.uuid4())
    session = CLIENT.post("/api/v1/device-sessions", json={
        "event_id": "e2e-session-event",
        "session_id": session_id,
        "device_id": "E2E-PC-A",
        "mode": "USER / STUDENT MODE",
    }, headers=device_headers)
    assert session.status_code == 200
    assert CLIENT.post("/api/v1/application-sessions", json={
        "event_id": "e2e-application-a",
        "device_id": "E2E-PC-A",
        "device_session_id": session_id,
        "process_name": "python.exe",
        "started_at": time.time() - 60,
        "ended_at": None,
        "duration_seconds": 60,
    }, headers=device_headers).status_code == 202
    assert CLIENT.post("/api/v1/web-activity", json={
        "event_id": "e2e-web-a",
        "device_id": "E2E-PC-A",
        "device_session_id": session_id,
        "browser": "TestBrowser",
        "domain": "example.test",
        "url_path": None,
        "timestamp": time.time(),
    }, headers=device_headers).status_code == 202
    assert CLIENT.post("/api/v1/file-activity", json={
        "event_id": "e2e-file-a",
        "device_id": "E2E-PC-A",
        "device_session_id": session_id,
        "timestamp": time.time(),
        "operation": "FILE_CREATE",
        "file_name": "metadata-only.txt",
        "file_extension": ".txt",
        "directory": "C:/Development",
        "process_name": "python.exe",
    }, headers=device_headers).status_code == 202


def test_authenticated_rest_path_and_unauthorized_rejection():
    assert CLIENT.get("/api/v1/devices").status_code == 401
    assert CLIENT.get("/api/v1/labs").status_code == 401
    assert CLIENT.get("/api/v1/devices/E2E-PC-A/applications").status_code == 401

    token = _login("e2e-super", "e2e-super development password")
    headers = _headers(token)
    assert CLIENT.get("/api/v1/devices", headers=headers).status_code == 200
    assert CLIENT.get("/api/v1/labs", headers=headers).status_code == 200
    assert CLIENT.get("/api/v1/devices/E2E-PC-A/applications", headers=headers).status_code == 200
    assert CLIENT.get("/api/v1/devices/E2E-PC-A/web-activity", headers=headers).status_code == 200
    assert CLIENT.get("/api/v1/devices/E2E-PC-A/file-activity", headers=headers).status_code == 200


def test_lab_admin_cannot_read_other_lab_activity_but_super_admin_can():
    lab_token = _login("e2e-lab-a", "e2e-lab-a development password")
    lab_headers = _headers(lab_token)
    devices = CLIENT.get("/api/v1/devices", headers=lab_headers).json()
    assert {device["lab_id"] for device in devices} == {"E2E-LAB-A"}
    assert CLIENT.get("/api/v1/devices/E2E-PC-B/applications", headers=lab_headers).status_code == 403

    super_token = _login("e2e-super", "e2e-super development password")
    assert CLIENT.get("/api/v1/devices/E2E-PC-B/applications", headers=_headers(super_token)).status_code == 200


def test_disabled_admin_cannot_login_or_use_existing_session():
    token = _login("e2e-disabled", "e2e-disabled development password")
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username="e2e-disabled").one()
        account.enabled = False
        db.commit()
    assert CLIENT.get("/api/v1/devices", headers=_headers(token)).status_code == 401
    attempt_id = str(uuid.uuid4())
    assert CLIENT.post("/api/v1/admin/access-attempt", json={
        "event_id": attempt_id,
        "device_id": "E2E-LOGIN",
    }, headers={"X-Device-Token": E2E_DEVICE_TOKENS["E2E-LOGIN"]}).status_code == 200
    assert CLIENT.post("/api/v1/auth/admin/login", json={
        "event_id": attempt_id,
        "device_id": "E2E-LOGIN",
        "username": "e2e-disabled",
        "password": "e2e-disabled development password",
    }).status_code == 401
