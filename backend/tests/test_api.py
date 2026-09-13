import asyncio
import os
from uuid import uuid4

import httpx
import uuid

# IMPORTANT: set the test database URL before importing the app so each pytest run
# gets a unique SQLite database and does not share a fixed temporary file.
from backend.app.main import app
from backend.app.core.database import SessionLocal, engine
from backend.app.models.models import AdminAccount, AdminLabAssignment, AdminSession, Lab
from backend.app.services.auth import AuthService

# This module intentionally relies on the pytest-scoped temp DB configured by
# backend/tests/conftest.py. The production engine is not replaced or reused across
# isolated runs.
auth_service = AuthService()
with SessionLocal() as setup_db:
    if setup_db.query(AdminAccount).filter_by(username="phase3-admin").first() is None:
        auth_service.create_account(setup_db, "phase3-admin", "correct horse battery staple", "LAB_ADMIN")
        auth_service.create_account(setup_db, "phase3-super", "correct horse battery staple super", "SUPER_ADMIN")
        setup_db.commit()


def request(method: str, url: str, **kwargs) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, url, **kwargs)
    return asyncio.run(send())


def test_health():
    response = request("GET", "/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_register_and_receive_telemetry():
    registration = request("POST", "/api/v1/devices/register", json={
        "device_id": "TEST-PC",
        "pc_number": "TEST-PC",
        "device_name": "Test PC",
        "lab_name": "TEST-LAB",
    })
    assert registration.status_code == 200
    telemetry_event = str(uuid4())
    telemetry = request("POST", "/api/v1/telemetry", json={
        "event_id": telemetry_event,
        "device_id": "TEST-PC",
        "collected_at": 1000,
        "cpu_percent": 20,
        "memory_percent": 30,
        "disk_percent": 40,
        "bytes_sent": 1,
        "bytes_received": 2,
        "uptime_seconds": 3,
    })
    assert telemetry.status_code == 202
    assert request("POST", "/api/v1/telemetry", json={
        "event_id": telemetry_event,
        "device_id": "TEST-PC", "collected_at": 1000, "cpu_percent": 20,
        "memory_percent": 30, "disk_percent": 40, "bytes_sent": 1,
        "bytes_received": 2, "uptime_seconds": 3,
    }).json() == {"status": "already_accepted"}


def test_sessions_activity_and_validation():
    session_payload = {"event_id": str(uuid4()), "session_id": str(uuid4()), "device_id": "TEST-PC", "mode": "USER / STUDENT MODE"}
    assert request("POST", "/api/v1/device-sessions", json=session_payload).status_code == 200
    session = request("POST", "/api/v1/device-sessions", json={**session_payload, "event_id": str(uuid4())}).json()
    assert request("POST", f"/api/v1/device-sessions/{session['session_id']}/end", json={"event_id": str(uuid4()), "ended_at": 1010}).status_code == 200
    assert request("POST", "/api/v1/activity", json={"event_id": str(uuid4()), "device_id": "TEST-PC", "last_user_interaction": 990, "last_interaction": 990, "idle_seconds": 10}).status_code == 202
    assert request("POST", "/api/v1/application-sessions", json={"event_id": str(uuid4()), "device_id": "TEST-PC", "process_name": "python.exe", "started_at": 1000, "ended_at": 1010, "duration_seconds": 10, "device_session_id": session["session_id"]}).status_code == 202
    assert request("POST", "/api/v1/telemetry", json={"device_id": "TEST-PC", "collected_at": 1000, "cpu_percent": 101, "memory_percent": 30, "disk_percent": 40, "bytes_sent": 1, "bytes_received": 2, "uptime_seconds": 3}).status_code == 422


def test_admin_access_authentication_rbac_and_logout():
    event_id = str(uuid.uuid4())
    assert request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "TEST-PC"}).json() == {"status": "PENDING"}
    login = request("POST", "/api/v1/auth/admin/login", json={"event_id": event_id, "device_id": "TEST-PC", "username": "phase3-admin", "password": "correct horse battery staple"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username="phase3-admin").one()
        lab = db.query(Lab).filter_by(name="TEST-LAB").one()
        db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=account.admin_id, lab_id=lab.lab_id, active=True))
        db.commit()
    devices = request("GET", "/api/v1/devices", headers={"Authorization": f"Bearer {token}"})
    assert devices.status_code == 200
    assert devices.json()[0]["device_id"] == "TEST-PC"
    assert devices.json()[0]["telemetry"]["cpu_percent"] == 20
    assert request("GET", "/api/v1/admin/super-admin-check", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert request("POST", "/api/v1/auth/admin/logout", headers={"Authorization": f"Bearer {token}"}).json() == {"status": "LOGGED_OUT"}
    assert request("GET", "/api/v1/admin/super-admin-check", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_failed_admin_login_is_generic_and_cancel_is_audited():
    event_id = str(uuid.uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "TEST-PC"})
    failed = request("POST", "/api/v1/auth/admin/login", json={"event_id": event_id, "device_id": "TEST-PC", "username": "unknown-user", "password": "wrong"})
    assert failed.status_code == 401
    assert failed.json()["detail"] == "Invalid administrator credentials"
    cancelled_id = str(uuid.uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": cancelled_id, "device_id": "TEST-PC"})
    assert request("POST", f"/api/v1/admin/access-attempt/{cancelled_id}/cancel").json() == {"status": "CANCELLED"}


def test_super_admin_and_expired_session():
    event_id = str(uuid.uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "TEST-PC"})
    login = request("POST", "/api/v1/auth/admin/login", json={"event_id": event_id, "device_id": "TEST-PC", "username": "phase3-super", "password": "correct horse battery staple super"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    assert request("GET", "/api/v1/admin/super-admin-check", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    with __import__("backend.app.core.database", fromlist=["SessionLocal"]).SessionLocal() as db:
        session = db.query(AdminSession).filter_by(admin_session_id=login.json()["admin_session_id"]).one()
        session.expires_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc) - __import__("datetime").timedelta(seconds=1)
        db.commit()
    assert request("GET", "/api/v1/admin/super-admin-check", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_password_is_stored_only_as_scrypt_hash():
    with __import__("backend.app.core.database", fromlist=["SessionLocal"]).SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username="phase3-admin").one()
        assert account.password_hash.startswith("scrypt$")
        assert "correct horse battery staple" not in account.password_hash


def test_web_and_file_activity_are_correlated_and_idempotent():
    session_payload = {"event_id": str(uuid4()), "session_id": str(uuid4()), "device_id": "TEST-PC", "mode": "USER / STUDENT MODE"}
    session = request("POST", "/api/v1/device-sessions", json=session_payload).json()
    web = {"event_id": str(uuid4()), "device_id": "TEST-PC", "device_session_id": session["session_id"], "browser": "Chrome", "domain": None, "url_path": None, "timestamp": 1000}
    file_event = {"event_id": str(uuid4()), "device_id": "TEST-PC", "device_session_id": session["session_id"], "timestamp": 1001, "operation": "FILE_CREATE", "file_name": "report.txt", "file_extension": ".txt", "directory": "C:/Lab"}
    assert request("POST", "/api/v1/web-activity", json=web).status_code == 202
    assert request("POST", "/api/v1/web-activity", json=web).json() == {"status": "already_accepted"}
    assert request("POST", "/api/v1/file-activity", json=file_event).status_code == 202
    assert request("GET", "/api/v1/devices/TEST-PC/web-activity").json()[0]["device_session_id"] == session["session_id"]
    assert request("GET", "/api/v1/devices/TEST-PC/file-activity").json()[0]["file_name"] == "report.txt"
    assert request("POST", "/api/v1/web-activity", json={**web, "device_session_id": str(uuid4())}).status_code == 404
