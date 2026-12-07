"""Phase 5 Backend Tests: Administrator Mode, Authentication, Session Lifecycle,
Multi-Tenant Authorization, and Safety Gates.

Tests:
1. Administrator login requires prior registered access-attempt.
2. Invalid administrator credentials are rejected with HTTP 401 and recorded as FAILED.
3. Pending access attempt does not grant administrator privileges.
4. Brute force defense: 5 failed logins within 5 minutes locks the account.
5. Missing or invalid Bearer token returns HTTP 401.
6. Expired session token is rejected with HTTP 401 and transitioned to EXPIRED.
7. Logout immediately revokes the session; subsequent request returns HTTP 401.
8. Lab-scoped admin cannot access restricted data of another laboratory (HTTP 403 + DENIED audit).
9. Super admin retains cross-lab management authority.
10. Safety invariants: shutdown flags remain False; MediaPipe webcam presence is rejected
    by PresenceValidator as an unapproved provider and cannot authorize shutdown.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import os
from agent.app.core.config import AgentConfig
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccessEvent,
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    AuthorizationAuditEvent,
    Device,
    Lab,
)
from backend.app.services.auth import AuthService
from agent.app.monitoring.presence import (
    BasePresenceProvider,
    PresenceReading,
    PresenceState,
    PresenceValidator,
)


def send_request(method: str, url: str, **kwargs) -> httpx.Response:
    async def _send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, url, **kwargs)
    return asyncio.run(_send())


@pytest.fixture(autouse=True)
def setup_test_entities():
    """Ensure baseline test labs, devices, and admin accounts exist."""
    auth = AuthService()
    with SessionLocal() as db:
        # Create Lab-X and Lab-Y
        for lab_id in ("LAB-X", "LAB-Y"):
            if db.get(Lab, lab_id) is None:
                db.add(Lab(lab_id=lab_id, name=f"Laboratory {lab_id}"))

        # Create devices PC-X and PC-Y
        for dev_id, lab_id in (("PC-X-01", "LAB-X"), ("PC-Y-01", "LAB-Y")):
            if db.get(Device, dev_id) is None:
                db.add(Device(
                    device_id=dev_id, pc_number=dev_id,
                    device_name=dev_id, lab_name=lab_id, lab_id=lab_id,
                    last_seen_at=datetime.now(timezone.utc),
                ))

        # Create test accounts
        accounts = [
            ("p5-super", "SuperSecretPass123!", "SUPER_ADMIN"),
            ("p5-labadmin", "LabAdminPass123!", "LAB_ADMIN"),
            ("p5-locked", "LockedAccountPass123!", "LAB_ADMIN"),
        ]
        for uname, pwd, role in accounts:
            existing = db.query(AdminAccount).filter_by(username=uname).first()
            if existing is None:
                auth.create_account(db, uname, pwd, role)

        # Assign p5-labadmin strictly to LAB-X
        admin = db.query(AdminAccount).filter_by(username="p5-labadmin").first()
        if admin:
            existing_assign = db.query(AdminLabAssignment).filter_by(
                admin_id=admin.admin_id, lab_id="LAB-X", active=True
            ).first()
            if not existing_assign:
                db.add(AdminLabAssignment(
                    assignment_id=str(uuid.uuid4()),
                    admin_id=admin.admin_id,
                    lab_id="LAB-X",
                    active=True,
                ))

        db.commit()


# ---------------------------------------------------------------------------
# Task 3: Administrator Mode Authentication & Access Attempts
# ---------------------------------------------------------------------------

def test_admin_login_success_flow():
    """Admin login succeeds with registered access attempt and valid credentials."""
    event_id = str(uuid.uuid4())
    # 1. Register access attempt
    res_att = send_request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": event_id, "device_id": "PC-X-01",
    })
    assert res_att.status_code == 200

    # 2. Login
    res_login = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": "PC-X-01",
        "username": "p5-super",
        "password": "SuperSecretPass123!",
    })
    assert res_login.status_code == 200
    data = res_login.json()
    assert "access_token" in data
    assert data["role"] == "SUPER_ADMIN"

    # Verify event state in DB
    with SessionLocal() as db:
        evt = db.get(AdminAccessEvent, event_id)
        assert evt is not None
        assert evt.status == "AUTHORIZED"


def test_admin_login_rejects_invalid_credentials():
    """Invalid credentials return HTTP 401 and set event status to FAILED."""
    event_id = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": event_id, "device_id": "PC-X-01",
    })

    res_fail = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": "PC-X-01",
        "username": "p5-super",
        "password": "WrongPassword999!",
    })
    assert res_fail.status_code == 401
    assert "Invalid administrator credentials" in res_fail.text

    with SessionLocal() as db:
        evt = db.get(AdminAccessEvent, event_id)
        assert evt.status == "FAILED"


def test_pending_access_attempt_does_not_grant_privileges():
    """A pending access attempt creates an unauthenticated event, not an active session."""
    event_id = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": event_id, "device_id": "PC-X-01",
    })

    # Attempting to use event_id as Bearer token must fail
    res_protected = send_request("GET", "/api/v1/admin/super-admin-check", headers={
        "Authorization": f"Bearer {event_id}",
    })
    assert res_protected.status_code == 401

    with SessionLocal() as db:
        evt = db.get(AdminAccessEvent, event_id)
        assert evt.status == "PENDING"
        assert evt.admin_id is None


def test_expired_pending_access_attempt_cannot_complete_admin_login(monkeypatch):
    monkeypatch.setenv("SMARTLAB_ACCESS_ATTEMPT_TTL_SECONDS", "300")
    event_id = str(uuid.uuid4())
    created = send_request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": event_id, "device_id": "PC-X-01",
    })
    assert created.status_code == 200

    with SessionLocal() as db:
        event = db.get(AdminAccessEvent, event_id)
        event.attempted_at = datetime.now(timezone.utc) - timedelta(seconds=301)
        db.commit()

    response = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": "PC-X-01",
        "username": "p5-super",
        "password": "SuperSecretPass123!",
    })

    assert response.status_code == 400
    assert response.json()["detail"] == "Access event has expired"
    with SessionLocal() as db:
        event = db.get(AdminAccessEvent, event_id)
        assert event.status == "EXPIRED"


def test_expired_pending_access_attempt_cancel_transitions_to_expired(monkeypatch):
    monkeypatch.setenv("SMARTLAB_ACCESS_ATTEMPT_TTL_SECONDS", "300")
    event_id = str(uuid.uuid4())
    created = send_request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": event_id, "device_id": "PC-X-01",
    })
    assert created.status_code == 200

    with SessionLocal() as db:
        event = db.get(AdminAccessEvent, event_id)
        event.attempted_at = datetime.now(timezone.utc) - timedelta(seconds=301)
        db.commit()

    response = send_request("POST", f"/api/v1/admin/access-attempt/{event_id}/cancel")

    assert response.status_code == 409
    assert response.json()["detail"] == "Access event has expired"
    with SessionLocal() as db:
        event = db.get(AdminAccessEvent, event_id)
        assert event.status == "EXPIRED"


# ---------------------------------------------------------------------------
# Task 4: Session Expiry, Brute Force & Failure Handling
# ---------------------------------------------------------------------------

def test_account_lockout_after_five_failed_attempts():
    """5 consecutive failed logins for an account triggers lockout."""
    from backend.app.api.auth import failures

    # Reset any past failure counter for p5-locked
    failures["p5-locked"] = []

    for _ in range(5):
        evt_id = str(uuid.uuid4())
        send_request("POST", "/api/v1/admin/access-attempt", json={"event_id": evt_id, "device_id": "PC-X-01"})
        send_request("POST", "/api/v1/auth/admin/login", json={
            "event_id": evt_id, "device_id": "PC-X-01",
            "username": "p5-locked", "password": "WrongPassword!",
        })

    # 6th attempt with correct password must be rejected due to lockout
    evt_id6 = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={"event_id": evt_id6, "device_id": "PC-X-01"})
    res6 = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": evt_id6, "device_id": "PC-X-01",
        "username": "p5-locked", "password": "LockedAccountPass123!",
    })
    assert res6.status_code == 401
    assert "Invalid administrator credentials" in res6.text


def test_logout_invalidates_session_immediately():
    """Logging out marks session LOGGED_OUT and subsequent protected calls return HTTP 401."""
    event_id = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "PC-X-01"})
    login_res = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id, "device_id": "PC-X-01",
        "username": "p5-super", "password": "SuperSecretPass123!",
    })
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Verify token works before logout
    check_before = send_request("GET", "/api/v1/admin/super-admin-check", headers=headers)
    assert check_before.status_code == 200

    # Logout
    logout_res = send_request("POST", "/api/v1/auth/admin/logout", headers=headers)
    assert logout_res.status_code == 200
    assert logout_res.json()["status"] == "LOGGED_OUT"

    # Protected call after logout must return 401
    check_after = send_request("GET", "/api/v1/admin/super-admin-check", headers=headers)
    assert check_after.status_code == 401


def test_expired_session_token_is_rejected():
    """An expired token is detected by AuthService, updated to EXPIRED, and rejected with 401."""
    event_id = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "PC-X-01"})
    login_res = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id, "device_id": "PC-X-01",
        "username": "p5-super", "password": "SuperSecretPass123!",
    })
    session_id = login_res.json()["admin_session_id"]
    token = login_res.json()["access_token"]

    # Artificially expire the session in the database
    with SessionLocal() as db:
        sess = db.get(AdminSession, session_id)
        sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    # Request with expired token
    res = send_request("GET", "/api/v1/admin/super-admin-check", headers={
        "Authorization": f"Bearer {token}",
    })
    assert res.status_code == 401

    # Verify session status transitioned to EXPIRED in DB
    with SessionLocal() as db:
        sess = db.get(AdminSession, session_id)
        assert sess.status == "EXPIRED"


def test_role_downgrade_revokes_existing_rest_and_device_auth_sessions():
    """Downgrading an account revokes existing sessions so stale elevated privileges fail on all REST/WS endpoints."""
    from starlette.testclient import TestClient

    username = f"p5-downgrade-{uuid.uuid4().hex[:8]}"
    password = "DowngradeTestPass123!"
    with SessionLocal() as db:
        AuthService().create_account(db, username, password, "SUPER_ADMIN")
        db.commit()

    def _login_session() -> tuple[str, str]:
        event_id = str(uuid.uuid4())
        assert send_request("POST", "/api/v1/admin/access-attempt", json={
            "event_id": event_id, "device_id": "WEB_DASHBOARD",
        }).status_code == 200
        res = send_request("POST", "/api/v1/auth/admin/login", json={
            "event_id": event_id,
            "device_id": "WEB_DASHBOARD",
            "username": username,
            "password": password,
        })
        assert res.status_code == 200
        body = res.json()
        return body["admin_session_id"], body["access_token"]

    old_session_id, old_token = _login_session()
    old_headers = {"Authorization": f"Bearer {old_token}"}
    assert send_request("GET", "/api/v1/admin/super-admin-check", headers=old_headers).status_code == 200

    # Downgrade SUPER_ADMIN -> FACULTY while session is still active and unexpired
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username=username).one()
        account.role = "FACULTY"
        db.commit()

    # Old SUPER_ADMIN session must be rejected across require_super_admin, require_roles, require_session,
    # and resolve_optional_admin_session (/devices/register), and marked REVOKED in DB.
    assert send_request("GET", "/api/v1/admin/super-admin-check", headers=old_headers).status_code == 401
    with SessionLocal() as db:
        old_sess = db.get(AdminSession, old_session_id)
        assert old_sess.status == "REVOKED"
        assert old_sess.ended_at is not None

    assert send_request("GET", "/api/v1/dashboard/stats", headers=old_headers).status_code == 401
    assert send_request("GET", "/api/v1/devices/PC-X-01", headers=old_headers).status_code == 401
    assert send_request("POST", "/api/v1/policies", headers=old_headers, json={
        "lab_id": "LAB-X",
        "policy_name": "Stale Role Policy",
        "effective_from": datetime.now(timezone.utc).isoformat(),
        "idle_threshold_seconds": 1800,
    }).status_code == 401
    assert send_request("POST", "/api/v1/devices/register", headers=old_headers, json={
        "device_id": f"PC-DOWNGRADE-{uuid.uuid4().hex[:6]}",
        "pc_number": "PC-DG",
        "device_name": "PC DG",
        "lab_name": "LAB-X",
    }).status_code == 401

    # Consistency: WebSocket also rejects the stale-role session
    ws_client = TestClient(app)
    with pytest.raises(Exception):
        with ws_client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{old_token}"]) as ws:
            ws.receive_text()

    # Re-authenticating yields a FACULTY-scoped session: admin/super routes return 403, unassigned lab returns 403
    new_session_id, new_token = _login_session()
    new_headers = {"Authorization": f"Bearer {new_token}"}
    assert send_request("GET", "/api/v1/admin/super-admin-check", headers=new_headers).status_code == 403
    assert send_request("POST", "/api/v1/policies", headers=new_headers, json={
        "lab_id": "LAB-X",
        "policy_name": "Faculty Forbidden Policy",
        "effective_from": datetime.now(timezone.utc).isoformat(),
        "idle_threshold_seconds": 1800,
    }).status_code == 403
    assert send_request("GET", "/api/v1/devices/PC-Y-01", headers=new_headers).status_code == 403
    assert send_request("GET", "/api/v1/dashboard/stats", headers=new_headers).status_code == 200

    # Downgrading an existing session inside resolve_optional_admin_session directly also revokes it
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username=username).one()
        account.role = "STUDENT"
        db.commit()

    assert send_request("POST", "/api/v1/devices/register", headers=new_headers, json={
        "device_id": f"PC-DOWNGRADE2-{uuid.uuid4().hex[:6]}",
        "pc_number": "PC-DG2",
        "device_name": "PC DG2",
        "lab_name": "LAB-X",
    }).status_code == 401
    with SessionLocal() as db:
        sess2 = db.get(AdminSession, new_session_id)
        assert sess2.status == "REVOKED"


def test_disabled_or_deleted_account_revokes_existing_session():
    """Disabling or deleting an account revokes active sessions and blocks subsequent REST access."""
    from backend.app.api.auth import require_lab_access
    from fastapi import HTTPException

    username = f"p5-disable-{uuid.uuid4().hex[:8]}"
    password = "DisableTestPass123!"
    with SessionLocal() as db:
        account = AuthService().create_account(db, username, password, "LAB_ADMIN")
        account_id = account.admin_id
        db.commit()

    event_id = str(uuid.uuid4())
    assert send_request("POST", "/api/v1/admin/access-attempt", json={
        "event_id": event_id, "device_id": "WEB_DASHBOARD",
    }).status_code == 200
    login_res = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id, "device_id": "WEB_DASHBOARD",
        "username": username, "password": password,
    })
    assert login_res.status_code == 200
    sess_id = login_res.json()["admin_session_id"]
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Disable account -> session revoked with 401
    with SessionLocal() as db:
        acc = db.get(AdminAccount, account_id)
        acc.enabled = False
        db.commit()

    assert send_request("GET", "/api/v1/dashboard/stats", headers=headers).status_code == 401
    with SessionLocal() as db:
        sess = db.get(AdminSession, sess_id)
        assert sess.status == "REVOKED"
        # Direct require_lab_access call with revoked session must also fail closed with 401
        with pytest.raises(HTTPException) as exc_info:
            require_lab_access(sess, "LAB-X", db)
        assert exc_info.value.status_code == 401

    # Deleted account scenario on a fresh session -> also revokes with 401
    del_user = f"p5-del-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        acc2 = AuthService().create_account(db, del_user, password, "SUPER_ADMIN")
        sess2, tok2 = AuthService().create_session(db, acc2, "WEB_DASHBOARD")
        sess2_id = sess2.admin_session_id
        acc2_id = acc2.admin_id
        db.commit()
    with SessionLocal() as db:
        from sqlalchemy import text

        db.execute(text("PRAGMA foreign_keys=OFF"))
        db.execute(text("DELETE FROM admin_accounts WHERE admin_id = :aid"), {"aid": acc2_id})
        db.commit()
    assert send_request("GET", "/api/v1/admin/super-admin-check", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
    with SessionLocal() as db:
        assert db.get(AdminSession, sess2_id).status == "REVOKED"


# ---------------------------------------------------------------------------
# Task 3 & 4: Multi-Tenant Lab Isolation
# ---------------------------------------------------------------------------

def test_lab_admin_cannot_access_other_lab_data():
    """Lab-scoped administrator assigned to LAB-X is forbidden from accessing LAB-Y."""
    event_id = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "PC-X-01"})
    login_res = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id, "device_id": "PC-X-01",
        "username": "p5-labadmin", "password": "LabAdminPass123!",
    })
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Allowed: Access device in assigned lab LAB-X
    res_x = send_request("GET", "/api/v1/devices/PC-X-01", headers=headers)
    assert res_x.status_code == 200

    # 2. Forbidden: Access device in unassigned lab LAB-Y
    res_y = send_request("GET", "/api/v1/devices/PC-Y-01", headers=headers)
    assert res_y.status_code == 403

    # 3. Forbidden: Access schedules in unassigned lab LAB-Y
    res_sched = send_request("GET", "/api/v1/labs/LAB-Y/schedules", headers=headers)
    assert res_sched.status_code == 403

    # Verify AuthorizationAuditEvent was recorded
    with SessionLocal() as db:
        audit = db.query(AuthorizationAuditEvent).filter_by(
            resource_lab_id="LAB-Y", result="DENIED"
        ).first()
        assert audit is not None


def test_super_admin_has_unrestricted_lab_access():
    """SUPER_ADMIN can access devices in any lab."""
    event_id = str(uuid.uuid4())
    send_request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": "PC-X-01"})
    login_res = send_request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id, "device_id": "PC-X-01",
        "username": "p5-super", "password": "SuperSecretPass123!",
    })
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert send_request("GET", "/api/v1/devices/PC-X-01", headers=headers).status_code == 200
    assert send_request("GET", "/api/v1/devices/PC-Y-01", headers=headers).status_code == 200


# ---------------------------------------------------------------------------
# Task 5: Safety Invariants & Shutdown Isolation
# ---------------------------------------------------------------------------

def test_shutdown_safety_invariants_remain_disabled():
    """Verify that both shutdown flags remain strictly False in environment and config."""
    assert os.getenv("SMARTLAB_SHUTDOWN_ENABLED", "false").lower() in {"false", "0", "no"}
    assert os.getenv("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED", "false").lower() in {"false", "0", "no"}
    agent_cfg = AgentConfig.from_environment()
    assert agent_cfg.shutdown_enabled is False
    assert agent_cfg.shutdown_execution_enabled is False


def test_mediapipe_webcam_cannot_authorize_shutdown():
    """MediaPipe webcam presence diagnostics provider is strictly unapproved for shutdown.
    PresenceValidator must reject it with UNAPPROVED_PROVIDER_IMPLEMENTATION.
    """
    class MockUnapprovedMediaPipeProvider(BasePresenceProvider):
        is_real_sensor = True

        def capture_presence(self) -> PresenceReading:
            return PresenceReading(
                state=PresenceState.ABSENT,
                timestamp=datetime.now(timezone.utc),
                confidence=0.9,
                provider_name="mediapipe_presence_diagnostics",
                is_real_sensor=True,
            )

    provider = MockUnapprovedMediaPipeProvider()
    reading = provider.capture_presence()
    authorized, reason = PresenceValidator.validate_provider_authorization(provider, reading)
    assert authorized is False
    assert "UNAPPROVED_PROVIDER_IMPLEMENTATION" in reason
