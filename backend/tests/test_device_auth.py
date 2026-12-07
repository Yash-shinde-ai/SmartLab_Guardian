from __future__ import annotations

import hashlib
import logging
import time
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    AuthorizationAuditEvent,
    Device,
    Lab,
)
from backend.app.schemas.schemas import DeviceResponse
from backend.app.services.auth import AuthService

TEST_ENROLLMENT_KEY = "test-stage2c-enrollment-key-9f8e7d6c5b4a"
_AUTH_SERVICE = AuthService()


def _create_admin_headers(
    username: str,
    role: str,
    assigned_labs: list[str] | None = None,
) -> tuple[str, dict[str, str]]:
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username=username).first()
        if account is None:
            account = _AUTH_SERVICE.create_account(
                db,
                username,
                "correct horse battery staple admin",
                role,
            )
        for lab_id in assigned_labs or []:
            if db.get(Lab, lab_id) is None:
                db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
                db.flush()
            existing = db.query(AdminLabAssignment).filter_by(
                admin_id=account.admin_id,
                lab_id=lab_id,
            ).first()
            if existing is None:
                db.add(
                    AdminLabAssignment(
                        assignment_id=str(uuid4()),
                        admin_id=account.admin_id,
                        lab_id=lab_id,
                        active=True,
                    )
                )
            elif not existing.active:
                existing.active = True
        _, raw_token = _AUTH_SERVICE.create_session(db, account, "WEB_DASHBOARD")
        db.commit()
        return account.admin_id, {"Authorization": f"Bearer {raw_token}"}


def _register(
    client: TestClient,
    device_id: str,
    *,
    monkeypatch: pytest.MonkeyPatch,
    lab_name: str = "DEVICE-AUTH-LAB",
) -> str:
    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", TEST_ENROLLMENT_KEY)
    response = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": lab_name,
        },
        headers={"X-Device-Token": "", "X-Enrollment-Key": TEST_ENROLLMENT_KEY},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_issued"] is True
    assert body["device_token"]
    return body["device_token"]


def test_unauthenticated_enrollment_fails_closed_even_without_or_with_key(monkeypatch):
    client = TestClient(app)
    device_id = f"PC-UNAUTH-{uuid4().hex[:6]}"
    lab_name = f"LAB-UNAUTH-{uuid4().hex[:6]}"

    # Fail closed when enrollment key env var is unset
    monkeypatch.delenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", raising=False)
    res_no_env = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": lab_name,
        },
        headers={"X-Enrollment-Key": TEST_ENROLLMENT_KEY},
    )
    assert res_no_env.status_code == 401

    # Fail closed when enrollment key env var is configured but header missing/wrong
    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", TEST_ENROLLMENT_KEY)
    res_missing = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": lab_name,
        },
    )
    assert res_missing.status_code == 401

    res_wrong = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": lab_name,
        },
        headers={"X-Enrollment-Key": "wrong-enrollment-key"},
    )
    assert res_wrong.status_code == 401

    with SessionLocal() as db:
        assert db.get(Device, device_id) is None
        assert db.get(Lab, lab_name) is None


def test_unauthenticated_client_cannot_claim_existing_unprovisioned_pc01(monkeypatch):
    client = TestClient(app)
    lab_id = f"LAB-PRE-{uuid4().hex[:6]}"
    device_id = f"PC-01-{uuid4().hex[:6]}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.add(
            Device(
                device_id=device_id,
                pc_number="PC-01",
                device_name="Original Workstation",
                lab_name=lab_id,
                lab_id=lab_id,
                device_token_hash=None,
                device_token_created_at=None,
            )
        )
        db.commit()

    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", TEST_ENROLLMENT_KEY)
    hijack = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": "HIJACKED",
            "device_name": "Attacker Machine",
            "lab_name": "ATTACKER-LAB",
        },
    )
    assert hijack.status_code == 401

    with SessionLocal() as db:
        device = db.get(Device, device_id)
        assert device is not None
        assert device.device_name == "Original Workstation"
        assert device.lab_id == lab_id
        assert device.device_token_hash is None
        assert db.get(Lab, "ATTACKER-LAB") is None


def test_web_dashboard_identity_cannot_be_enrolled_as_device(monkeypatch):
    client = TestClient(app)
    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", TEST_ENROLLMENT_KEY)
    response = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": "WEB_DASHBOARD",
            "pc_number": "WEB_DASHBOARD",
            "device_name": "Fake Dashboard",
            "lab_name": "LAB-01",
        },
        headers={"X-Enrollment-Key": TEST_ENROLLMENT_KEY},
    )
    assert response.status_code == 400


def test_reregistration_with_device_token_preserves_token_and_blocks_takeover(monkeypatch):
    client = TestClient(app)
    device_id = f"PC-KEEP-{uuid4().hex[:6]}"
    lab_name = f"LAB-KEEP-{uuid4().hex[:6]}"
    token = _register(client, device_id, monkeypatch=monkeypatch, lab_name=lab_name)

    with SessionLocal() as db:
        before = db.get(Device, device_id)
        assert before is not None
        before_hash = before.device_token_hash
        before_created = before.device_token_created_at

    # Enrollment key alone cannot overwrite or rotate an already-enrolled device
    res_hijack_with_key = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Hijack Attempt",
            "lab_name": lab_name,
        },
        headers={"X-Device-Token": "", "X-Enrollment-Key": TEST_ENROLLMENT_KEY},
    )
    assert res_hijack_with_key.status_code == 409

    # Unauthenticated caller still gets 401 (no existence oracle)
    res_unauth = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Unauth Attempt",
            "lab_name": lab_name,
        },
        headers={"X-Device-Token": ""},
    )
    assert res_unauth.status_code == 401

    # Self-re-registration with valid X-Device-Token updates metadata without rotating token
    res_refresh = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Updated Workstation Name",
            "lab_name": lab_name,
        },
        headers={"X-Device-Token": token},
    )
    assert res_refresh.status_code == 200, res_refresh.text
    refresh_body = res_refresh.json()
    assert refresh_body["device_token"] is None
    assert refresh_body["token_issued"] is False
    assert refresh_body["device_name"] == "Updated Workstation Name"

    with SessionLocal() as db:
        after = db.get(Device, device_id)
        assert after is not None
        assert after.device_token_hash == before_hash
        assert after.device_token_created_at == before_created

    # Enrolled device cannot reassign itself to a different/non-existent lab
    res_lab_escape = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Updated Workstation Name",
            "lab_name": f"NEW-LAB-{uuid4().hex[:6]}",
        },
        headers={"X-Device-Token": token},
    )
    assert res_lab_escape.status_code == 403

    # Original token remains valid on protected telemetry endpoint
    res_tel = client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 15,
            "memory_percent": 30,
            "disk_percent": 40,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 120,
        },
        headers={"X-Device-Token": token},
    )
    assert res_tel.status_code == 202


def test_admin_enrollment_rbac_and_lab_scoping(monkeypatch):
    client = TestClient(app)
    monkeypatch.delenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", raising=False)
    lab_a = f"LAB-ENR-A-{uuid4().hex[:6]}"
    lab_b = f"LAB-ENR-B-{uuid4().hex[:6]}"
    _, super_headers = _create_admin_headers(f"enr-super-{uuid4().hex[:4]}", "SUPER_ADMIN")
    _, lab_a_headers = _create_admin_headers(f"enr-laba-{uuid4().hex[:4]}", "LAB_ADMIN", [lab_a])
    _, faculty_headers = _create_admin_headers(f"enr-fac-{uuid4().hex[:4]}", "FACULTY", [lab_a])
    _, student_headers = _create_admin_headers(f"enr-stu-{uuid4().hex[:4]}", "STUDENT", [lab_a])

    with SessionLocal() as db:
        if db.get(Lab, lab_b) is None:
            db.add(Lab(lab_id=lab_b, name=lab_b, active=True))
            db.commit()

    # FACULTY & STUDENT denied
    for hdrs in (faculty_headers, student_headers):
        res = client.post(
            "/api/v1/devices/register",
            json={
                "device_id": f"PC-DENY-{uuid4().hex[:6]}",
                "pc_number": "PC-DENY",
                "device_name": "PC-DENY",
                "lab_name": lab_a,
            },
            headers=hdrs,
        )
        assert res.status_code == 403

    # LAB_ADMIN denied for foreign lab or creating brand-new lab
    assert client.post(
        "/api/v1/devices/register",
        json={
            "device_id": f"PC-FOR-{uuid4().hex[:6]}",
            "pc_number": "PC-FOR",
            "device_name": "PC-FOR",
            "lab_name": lab_b,
        },
        headers=lab_a_headers,
    ).status_code == 403

    assert client.post(
        "/api/v1/devices/register",
        json={
            "device_id": f"PC-NEWLAB-{uuid4().hex[:6]}",
            "pc_number": "PC-NEWLAB",
            "device_name": "PC-NEWLAB",
            "lab_name": f"UNCREATED-{uuid4().hex[:6]}",
        },
        headers=lab_a_headers,
    ).status_code == 403

    # LAB_ADMIN allowed in assigned lab
    dev_a = f"PC-LABA-{uuid4().hex[:6]}"
    res_ok = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": dev_a,
            "pc_number": dev_a,
            "device_name": dev_a,
            "lab_name": lab_a,
        },
        headers=lab_a_headers,
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["device_token"]

    # SUPER_ADMIN allowed to enroll into any/new lab
    dev_super = f"PC-SUP-{uuid4().hex[:6]}"
    res_super = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": dev_super,
            "pc_number": dev_super,
            "device_name": dev_super,
            "lab_name": f"SUPER-NEW-LAB-{uuid4().hex[:6]}",
        },
        headers=super_headers,
    )
    assert res_super.status_code == 200
    assert res_super.json()["device_token"]


def test_provision_rotate_and_revoke_lifecycle(monkeypatch, caplog):
    client = TestClient(app)
    monkeypatch.delenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", raising=False)
    lab_a = f"LAB-LIFE-A-{uuid4().hex[:6]}"
    lab_b = f"LAB-LIFE-B-{uuid4().hex[:6]}"
    device_id = f"PC-01-LIFE-{uuid4().hex[:6]}"
    caplog.set_level(logging.INFO, logger="backend.device_auth")

    super_id, super_headers = _create_admin_headers(f"life-super-{uuid4().hex[:4]}", "SUPER_ADMIN")
    _, lab_a_headers = _create_admin_headers(f"life-laba-{uuid4().hex[:4]}", "LAB_ADMIN", [lab_a])
    _, lab_b_headers = _create_admin_headers(f"life-labb-{uuid4().hex[:4]}", "LAB_ADMIN", [lab_b])
    _, faculty_headers = _create_admin_headers(f"life-fac-{uuid4().hex[:4]}", "FACULTY", [lab_a])

    with SessionLocal() as db:
        if db.get(Lab, lab_a) is None:
            db.add(Lab(lab_id=lab_a, name=lab_a, active=True))
        db.add(
            Device(
                device_id=device_id,
                pc_number=device_id,
                device_name="Pre-Stage-2C PC",
                lab_name=lab_a,
                lab_id=lab_a,
                device_token_hash=None,
                device_token_created_at=None,
            )
        )
        db.commit()

    # Unauthenticated & insufficient role & foreign lab checks
    assert client.get(f"/api/v1/devices/{device_id}/token/status").status_code == 401
    assert client.post(f"/api/v1/devices/{device_id}/token/provision").status_code == 401
    assert client.post(f"/api/v1/devices/{device_id}/token/provision", headers=faculty_headers).status_code == 403
    assert client.post(f"/api/v1/devices/{device_id}/token/provision", headers=lab_b_headers).status_code == 403
    assert client.post("/api/v1/devices/NONEXISTENT/token/provision", headers=super_headers).status_code == 404

    # Status initially unenrolled
    status_before = client.get(f"/api/v1/devices/{device_id}/token/status", headers=lab_a_headers)
    assert status_before.status_code == 200
    assert status_before.json()["enrolled"] is False

    # Cannot rotate before provisioning
    assert client.post(f"/api/v1/devices/{device_id}/token/rotate", headers=lab_a_headers).status_code == 409

    # Provision initial token by assigned LAB_ADMIN
    prov = client.post(f"/api/v1/devices/{device_id}/token/provision", headers=lab_a_headers)
    assert prov.status_code == 200, prov.text
    token_1 = prov.json()["device_token"]
    assert token_1
    assert prov.json()["status"] == "PROVISIONED"
    assert prov.json()["enrolled"] is True

    # Re-provisioning an active device returns 409
    assert client.post(f"/api/v1/devices/{device_id}/token/provision", headers=super_headers).status_code == 409

    # Provisioned token works for telemetry
    assert client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": token_1},
    ).status_code == 202

    # Rotate token (foreign lab denied; SUPER_ADMIN succeeds)
    assert client.post(f"/api/v1/devices/{device_id}/token/rotate", headers=lab_b_headers).status_code == 403
    rot = client.post(f"/api/v1/devices/{device_id}/token/rotate", headers=super_headers)
    assert rot.status_code == 200
    token_2 = rot.json()["device_token"]
    assert token_2 and token_2 != token_1
    assert rot.json()["status"] == "ROTATED"

    # Old token immediately rejected; new token accepted
    assert client.post(
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id},
        headers={"X-Device-Token": token_1},
    ).status_code == 401
    assert client.post(
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id},
        headers={"X-Device-Token": token_2},
    ).status_code == 200

    # Revoke token clears hash to NULL and blocks both active token and unauthenticated re-register
    rev = client.post(f"/api/v1/devices/{device_id}/token/revoke", headers=lab_a_headers)
    assert rev.status_code == 200
    assert rev.json()["status"] == "REVOKED"
    assert rev.json()["enrolled"] is False

    with SessionLocal() as db:
        dev = db.get(Device, device_id)
        assert dev is not None
        assert dev.device_token_hash is None
        assert dev.device_token_created_at is None
        audits = (
            db.query(AuthorizationAuditEvent)
            .filter_by(resource_id=device_id)
            .all()
        )
        types = {(a.resource_type, a.result, a.admin_id) for a in audits}
        assert ("DEVICE_TOKEN_ROTATE", "ALLOWED", super_id) in types
        assert ("DEVICE_TOKEN_PROVISION", "DENIED", db.query(AdminAccount).filter(AdminAccount.username.like("life-labb-%")).order_by(AdminAccount.admin_id.desc()).first().admin_id) in types or any(
            a.resource_type == "DEVICE_TOKEN_PROVISION" and a.result == "DENIED" for a in audits
        )

    assert client.post(
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id},
        headers={"X-Device-Token": token_2},
    ).status_code == 401
    assert client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Reclaim Blocked",
            "lab_name": lab_a,
        },
        headers={"X-Device-Token": token_2},
    ).status_code == 401

    # Re-provisioning works once authorized again
    prov2 = client.post(f"/api/v1/devices/{device_id}/token/provision", headers=super_headers)
    assert prov2.status_code == 200
    token_3 = prov2.json()["device_token"]
    assert hashlib.sha256(token_3.encode("utf-8")).hexdigest() != hashlib.sha256(token_2.encode("utf-8")).hexdigest()
    assert token_1 not in caplog.text
    assert token_2 not in caplog.text
    assert token_3 not in caplog.text


def test_registration_returns_token_but_device_response_schema_does_not(monkeypatch):
    client = TestClient(app)
    token = _register(client, f"PC-AUTH-{uuid4().hex[:6]}", monkeypatch=monkeypatch)
    assert token
    assert "device_token" not in DeviceResponse.model_fields


def test_valid_device_token_accepts_telemetry(monkeypatch):
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    token = _register(client, device_id, monkeypatch=monkeypatch)
    response = client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": token},
    )
    assert response.status_code == 202


def test_missing_device_token_returns_401(monkeypatch):
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    _register(client, device_id, monkeypatch=monkeypatch)
    response = client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": ""},
    )
    assert response.status_code == 401


def test_wrong_device_token_returns_403(monkeypatch):
    client = TestClient(app)
    device_a = f"PC-AUTH-A-{uuid4().hex[:6]}"
    device_b = f"PC-AUTH-B-{uuid4().hex[:6]}"
    token_a = _register(client, device_a, monkeypatch=monkeypatch)
    _register(client, device_b, monkeypatch=monkeypatch)
    response = client.post(
        "/api/v1/activity",
        json={
            "event_id": str(uuid4()),
            "device_id": device_b,
            "recorded_at": time.time(),
            "idle_seconds": 1,
        },
        headers={"X-Device-Token": token_a},
    )
    assert response.status_code == 403


def test_raw_token_never_appears_in_device_auth_logs(caplog, monkeypatch):
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    token = _register(client, device_id, monkeypatch=monkeypatch)
    caplog.set_level(logging.INFO, logger="backend.device_auth")
    client.post(
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": time.time(),
            "cpu_percent": 10,
            "memory_percent": 20,
            "disk_percent": 30,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 100,
        },
        headers={"X-Device-Token": token},
    )
    assert token not in caplog.text


def test_both_energy_routes_require_and_accept_device_token(monkeypatch):
    client = TestClient(app)
    device_id = f"PC-AUTH-{uuid4().hex[:6]}"
    token = _register(client, device_id, monkeypatch=monkeypatch)
    payload = {
        "device_id": device_id,
        "duration_seconds": 3600,
        "power_watts": 100,
    }
    for path in ("/api/v1/analytics/energy/estimate", "/api/v1/energy/estimate"):
        assert client.post(path, json=payload, headers={"X-Device-Token": ""}).status_code == 401
        response = client.post(
            path,
            json=payload,
            headers={"X-Device-Token": token},
        )
        assert response.status_code == 200


def test_heartbeat_rejects_unregistered_device():
    client = TestClient(app)
    response = client.post(
        "/api/v1/devices/PC-NOT-REGISTERED/heartbeat",
        json={"device_id": "PC-NOT-REGISTERED"},
        headers={"X-Device-Token": "invalid-token"},
    )
    assert response.status_code == 401
