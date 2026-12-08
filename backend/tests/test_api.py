import asyncio
import uuid
from uuid import uuid4

import httpx
import pytest

# IMPORTANT: set the test database URL before importing the app so each pytest run
# gets a unique SQLite database and does not share a fixed temporary file.
from backend.app.main import app
from backend.app.core.database import SessionLocal, engine
from backend.app.models.models import AdminAccount, AdminLabAssignment, AdminSession, Lab, WorkstationStateHistory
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


@pytest.fixture(autouse=True)
def register_test_pc():
    response = request("POST", "/api/v1/devices/register", json={
        "device_id": "TEST-PC",
        "pc_number": "TEST-PC",
        "device_name": "Test PC",
        "lab_name": "TEST-LAB",
    })
    assert response.status_code == 200, response.text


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


def test_activity_idle_value_persists_and_is_returned_for_dashboard():
    device_id = f"IDLE-PIPELINE-{uuid4().hex[:8]}"
    assert request("POST", "/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": "Idle Pipeline Test",
        "lab_name": "IDLE-PIPELINE-LAB",
    }).status_code == 200

    import time
    now_ts = time.time()
    idle_seconds = 123.456
    event_id = str(uuid4())
    assert request("POST", "/api/v1/activity", json={
        "event_id": event_id,
        "device_id": device_id,
        "recorded_at": now_ts,
        "last_user_interaction": now_ts - idle_seconds,
        "last_interaction": now_ts - idle_seconds,
        "idle_seconds": idle_seconds,
    }).status_code == 202

    from backend.app.core.database import SessionLocal
    with SessionLocal() as db:
        stored = db.query(WorkstationStateHistory).filter_by(event_id=event_id).one()
        assert stored.idle_seconds == idle_seconds

    access_event_id = str(uuid4())
    assert request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": access_event_id,
        "device_id": device_id,
    }).status_code == 200
    login = request("POST", "/api/v1/auth/admin/login", json={
        "event_id": access_event_id,
        "device_id": device_id,
        "username": "phase3-super",
        "password": "correct horse battery staple super",
    })
    assert login.status_code == 200
    devices = request(
        "GET",
        "/api/v1/devices",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert devices.status_code == 200
    device = next(row for row in devices.json() if row["device_id"] == device_id)
    assert device["activity"]["idle_seconds"] == idle_seconds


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
    access_event_id = str(uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": access_event_id, "device_id": "TEST-PC"})
    login = request("POST", "/api/v1/auth/admin/login", json={"event_id": access_event_id, "device_id": "TEST-PC", "username": "phase3-super", "password": "correct horse battery staple super"})
    auth_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    session_payload = {"event_id": str(uuid4()), "session_id": str(uuid4()), "device_id": "TEST-PC", "mode": "USER / STUDENT MODE"}
    session = request("POST", "/api/v1/device-sessions", json=session_payload).json()
    web = {"event_id": str(uuid4()), "device_id": "TEST-PC", "device_session_id": session["session_id"], "browser": "Chrome", "domain": None, "url_path": None, "timestamp": 1000}
    file_event = {"event_id": str(uuid4()), "device_id": "TEST-PC", "device_session_id": session["session_id"], "timestamp": 1001, "operation": "FILE_CREATE", "file_name": "report.txt", "file_extension": ".txt", "directory": "C:/Lab"}
    assert request("POST", "/api/v1/web-activity", json=web).status_code == 202
    assert request("POST", "/api/v1/web-activity", json=web).json() == {"status": "already_accepted"}
    assert request("POST", "/api/v1/file-activity", json=file_event).status_code == 202
    assert request("GET", "/api/v1/devices/TEST-PC/web-activity").status_code == 401
    assert request("GET", "/api/v1/devices/TEST-PC/web-activity", headers=auth_headers).json()[0]["device_session_id"] == session["session_id"]
    assert request("GET", "/api/v1/devices/TEST-PC/file-activity", headers=auth_headers).json()[0]["file_name"] == "report.txt"
    browser_login_res = request("POST", "/api/v1/auth/browser/login", json={"username": "phase3-super", "password": "correct horse battery staple super"})
    assert browser_login_res.status_code == 200
    headers = {"Authorization": f"Bearer {browser_login_res.json()['access_token']}"}
    assert request("GET", "/api/v1/devices/TEST-PC/web-activity", headers=headers).json()[0]["device_session_id"] == session["session_id"]
    assert request("GET", "/api/v1/devices/TEST-PC/file-activity", headers=headers).json()[0]["file_name"] == "report.txt"
    assert request("POST", "/api/v1/web-activity", json={**web, "device_session_id": str(uuid4())}).status_code == 404


def test_dashboard_stats_and_role_scoping():
    # 1. Unauthenticated request must be rejected with 401
    assert request("GET", "/api/v1/dashboard/stats").status_code == 401

    # 2. Setup Super Admin session
    access_event_super = str(uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": access_event_super, "device_id": "TEST-PC"})
    login_super = request("POST", "/api/v1/auth/admin/login", json={
        "event_id": access_event_super,
        "device_id": "TEST-PC",
        "username": "phase3-super",
        "password": "correct horse battery staple super",
    })
    assert login_super.status_code == 200
    super_headers = {"Authorization": f"Bearer {login_super.json()['access_token']}"}

    # 3. Super admin stats
    stats_super = request("GET", "/api/v1/dashboard/stats", headers=super_headers)
    assert stats_super.status_code == 200
    data_super = stats_super.json()
    assert "total_labs" in data_super
    assert "total_workstations" in data_super
    assert "online_workstations" in data_super
    assert "offline_workstations" in data_super
    assert "idle_workstations" in data_super
    assert data_super["energy_saved_kwh"] is None
    assert data_super["energy_savings_usd"] is None

    # 4. Setup distinct lab and devices for Lab Admin test
    lab_scoped_id = f"SCOPED-LAB-{uuid4().hex[:6]}"
    with SessionLocal() as db:
        new_lab = Lab(lab_id=lab_scoped_id, name=f"Scoped Lab {lab_scoped_id}")
        db.add(new_lab)
        admin_account = db.query(AdminAccount).filter_by(username="phase3-admin").one()
        # Ensure assignment to this new lab
        db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=admin_account.admin_id, lab_id=lab_scoped_id, active=True))
        db.commit()

    device_scoped_id = f"SCOPED-PC-{uuid4().hex[:6]}"
    request("POST", "/api/v1/devices/register", json={
        "device_id": device_scoped_id,
        "pc_number": device_scoped_id,
        "device_name": "Scoped PC",
        "lab_name": f"Scoped Lab {lab_scoped_id}",
    })

    # Login as Lab Admin
    access_event_admin = str(uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": access_event_admin, "device_id": device_scoped_id})
    login_admin = request("POST", "/api/v1/auth/admin/login", json={
        "event_id": access_event_admin,
        "device_id": device_scoped_id,
        "username": "phase3-admin",
        "password": "correct horse battery staple",
    })
    assert login_admin.status_code == 200
    admin_headers = {"Authorization": f"Bearer {login_admin.json()['access_token']}"}

    stats_admin = request("GET", "/api/v1/dashboard/stats", headers=admin_headers)
    assert stats_admin.status_code == 200
    data_admin = stats_admin.json()
    assert data_admin["total_workstations"] >= 1
    assert data_admin["total_labs"] >= 1


def test_dashboard_stats_empty_lab_no_division_error():
    empty_lab_id = f"EMPTY-LAB-{uuid4().hex[:6]}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=empty_lab_id, name=f"Empty Lab {empty_lab_id}"))
        admin_empty = AdminAccount(admin_id=str(uuid4()), username=f"empty-admin-{uuid4().hex[:4]}", password_hash="scrypt$dummy", role="LAB_ADMIN", enabled=True)
        db.add(admin_empty)
        db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=admin_empty.admin_id, lab_id=empty_lab_id, active=True))
        db.commit()

        # Create session directly
        from backend.app.models.models import AdminSession
        import secrets
        raw_token = secrets.token_hex(32)
        import hashlib
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        from datetime import datetime, timezone, timedelta
        session = AdminSession(
            admin_session_id=str(uuid4()),
            admin_id=admin_empty.admin_id,
            device_id="TEST-PC",
            role="LAB_ADMIN",
            token_hash=token_hash,
            started_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            status="ACTIVE",
        )
        db.add(session)
        db.commit()

    res = request("GET", "/api/v1/dashboard/stats", headers={"Authorization": f"Bearer {raw_token}"})
    assert res.status_code == 200
    data = res.json()
    assert data["total_labs"] == 1
    assert data["total_workstations"] == 0
    assert data["online_workstations"] == 0
    assert data["offline_workstations"] == 0
    assert data["idle_workstations"] == 0


def test_audit_logs_pagination_ordering_and_security():
    # 1. Unauthenticated request rejected
    assert request("GET", "/api/v1/audit-logs").status_code == 401

    # 2. Super admin login
    access_event_super = str(uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": access_event_super, "device_id": "TEST-PC"})
    login_super = request("POST", "/api/v1/auth/admin/login", json={
        "event_id": access_event_super,
        "device_id": "TEST-PC",
        "username": "phase3-super",
        "password": "correct horse battery staple super",
    })
    super_headers = {"Authorization": f"Bearer {login_super.json()['access_token']}"}

    # 3. Seed audit events with distinct timestamps
    from backend.app.models.models import AuthorizationAuditEvent
    from datetime import datetime, timezone, timedelta
    lab_id = "TEST-LAB"
    with SessionLocal() as db:
        admin = db.query(AdminAccount).filter_by(username="phase3-super").one()
        for i in range(5):
            db.add(AuthorizationAuditEvent(
                event_id=f"AUDIT-TEST-{i}-{uuid4().hex[:6]}",
                admin_id=admin.admin_id,
                resource_type="DEVICE",
                resource_id=f"DEV-{i}",
                resource_lab_id=lab_id,
                result="ALLOWED" if i % 2 == 0 else "DENIED",
                recorded_at=datetime.now(timezone.utc) - timedelta(minutes=10 - i),
            ))
        db.commit()

    # 4. Query with pagination limit=2, offset=0
    res = request("GET", "/api/v1/audit-logs?limit=2&offset=0", headers=super_headers)
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 2
    assert "X-Total-Count" in res.headers
    assert int(res.headers["X-Total-Count"]) >= 5

    # Check that sensitive fields are NOT present
    for item in items:
        assert "password" not in item
        assert "password_hash" not in item
        assert "token" not in item
        assert "token_hash" not in item
        assert "event_id" in item
        assert "resource_type" in item
        assert "result" in item

    # Check deterministic ordering: newest first
    t0 = datetime.fromisoformat(items[0]["recorded_at"])
    t1 = datetime.fromisoformat(items[1]["recorded_at"])
    assert t0 >= t1

    # 5. Invalid pagination validation
    assert request("GET", "/api/v1/audit-logs?limit=0", headers=super_headers).status_code == 422
    assert request("GET", "/api/v1/audit-logs?limit=101", headers=super_headers).status_code == 422
    assert request("GET", "/api/v1/audit-logs?offset=-1", headers=super_headers).status_code == 422


def test_audit_logs_lab_admin_scoping():
    # Setup two labs and one Lab Admin assigned only to LAB-X
    lab_x = f"LAB-X-{uuid4().hex[:6]}"
    lab_y = f"LAB-Y-{uuid4().hex[:6]}"
    from backend.app.models.models import AdminSession, AuthorizationAuditEvent
    import secrets, hashlib
    from datetime import datetime, timezone, timedelta

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_x, name=f"Lab X {lab_x}"))
        db.add(Lab(lab_id=lab_y, name=f"Lab Y {lab_y}"))
        admin_x = AdminAccount(admin_id=str(uuid4()), username=f"admin-x-{uuid4().hex[:4]}", password_hash="scrypt$dummy", role="LAB_ADMIN", enabled=True)
        db.add(admin_x)
        db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=admin_x.admin_id, lab_id=lab_x, active=True))

        # Seed audit log for lab_x and lab_y
        db.add(AuthorizationAuditEvent(
            event_id=str(uuid4()),
            admin_id=admin_x.admin_id,
            resource_type="LAB",
            resource_id=lab_x,
            resource_lab_id=lab_x,
            result="ALLOWED",
            recorded_at=datetime.now(timezone.utc),
        ))
        db.add(AuthorizationAuditEvent(
            event_id=str(uuid4()),
            admin_id=admin_x.admin_id,
            resource_type="LAB",
            resource_id=lab_y,
            resource_lab_id=lab_y,
            result="DENIED",
            recorded_at=datetime.now(timezone.utc),
        ))

        raw_token = secrets.token_hex(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        session = AdminSession(
            admin_session_id=str(uuid4()),
            admin_id=admin_x.admin_id,
            device_id="TEST-PC",
            role="LAB_ADMIN",
            token_hash=token_hash,
            started_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            status="ACTIVE",
        )
        db.add(session)
        db.commit()

    headers = {"Authorization": f"Bearer {raw_token}"}
    # Requesting without filter should return only lab_x records
    res = request("GET", "/api/v1/audit-logs", headers=headers)
    assert res.status_code == 200
    for record in res.json():
        assert record["resource_lab_id"] != lab_y

    # Requesting lab_x explicitly is allowed
    res_x = request("GET", f"/api/v1/audit-logs?lab_id={lab_x}", headers=headers)
    assert res_x.status_code == 200
    assert len(res_x.json()) >= 1

    # Requesting unassigned lab_y explicitly must return 403 Forbidden
    res_y = request("GET", f"/api/v1/audit-logs?lab_id={lab_y}", headers=headers)
    assert res_y.status_code == 403
    assert "access denied" in res_y.json()["detail"].lower()

