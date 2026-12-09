import hashlib
import uuid

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminLabAssignment, Device, Lab, WorkstationEnrollment
from backend.app.services.auth import AuthService

client = TestClient(app, base_url="https://testserver")
auth_service = AuthService()


def _create_admin_with_lab(prefix: str):
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"{prefix}-LAB-{suffix}"
    with SessionLocal() as db:
        lab = Lab(lab_id=lab_id, name=f"{prefix} Lab {suffix}")
        db.add(lab)
        db.flush()
        admin = auth_service.create_account(
            db,
            f"{prefix.lower()}_admin_{suffix}",
            "StrongAdminPass-123!",
            "LAB_ADMIN",
        )
        db.flush()
        db.add(
            AdminLabAssignment(
                assignment_id=str(uuid.uuid4()),
                admin_id=admin.admin_id,
                lab_id=lab_id,
                active=True,
            )
        )
        _, raw_session = auth_service.create_session(db, admin, "WEB_DASHBOARD")
        db.commit()
    return lab_id, lab.name, {"Authorization": f"Bearer {raw_session}"}


def test_admin_device_enroll_syncs_token_and_workstation_enrollment_state():
    lab_id, lab_name, headers = _create_admin_with_lab("UNIFY-A")
    device_id = f"PC-UNIFY-{uuid.uuid4().hex[:6]}"

    enrolled = client.post(
        "/api/v1/admin/devices/enroll",
        headers=headers,
        json={
            "device_id": device_id,
            "pc_number": "01",
            "device_name": "Workstation 01",
            "lab_id": lab_id,
        },
    )
    assert enrolled.status_code == 201, enrolled.text
    token = enrolled.json()["token"]
    expected_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    with SessionLocal() as db:
        device = db.get(Device, device_id)
        assert device is not None
        assert device.credential_hash == expected_hash
        assert device.device_token_hash == expected_hash
        assert device.enrolled_at is not None
        assert device.device_token_created_at is not None

    status_res = client.get(f"/api/v1/devices/{device_id}/token/status", headers=headers)
    assert status_res.status_code == 200
    assert status_res.json()["enrolled"] is True

    workstations = client.get("/api/v1/workstation-enrollments", headers=headers).json()
    matched = [row for row in workstations if row["device_id"] == device_id]
    assert len(matched) == 1
    assert matched[0]["status"] == "ACTIVE"

    assert client.post(f"/api/v1/devices/{device_id}/token/provision", headers=headers).status_code == 409
    assert client.post(f"/api/v1/workstation-enrollments/{device_id}/retry", headers=headers).status_code == 409

    # Token issued from /admin/devices/enroll works with both X-SmartLab-Agent-Token and X-Device-Token
    assert (
        client.post(
            "/api/v1/devices/register",
            headers={"X-Device-Token": token},
            json={
                "device_id": device_id,
                "pc_number": "01",
                "device_name": "Workstation 01",
                "lab_name": lab_name,
            },
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/agent/{device_id}/control",
            headers={"X-SmartLab-Agent-Token": token},
        ).status_code
        == 200
    )

    # Revoking through /devices/{id}/token/revoke updates /admin/devices and refuses old token
    rev = client.post(f"/api/v1/devices/{device_id}/token/revoke", headers=headers)
    assert rev.status_code == 200
    assert rev.json()["enrolled"] is False

    managed = client.get("/api/v1/admin/devices", headers=headers).json()
    managed_row = next(row for row in managed if row["device_id"] == device_id)
    assert managed_row["enrolled"] is False

    assert (
        client.get(
            f"/api/v1/agent/{device_id}/control",
            headers={"X-SmartLab-Agent-Token": token},
        ).status_code
        == 401
    )

    # Re-issuing via /admin/devices/{id}/rotate-token restores ACTIVE enrollment and blocks old token
    rotated = client.post(f"/api/v1/admin/devices/{device_id}/rotate-token", headers=headers)
    assert rotated.status_code == 200
    new_token = rotated.json()["token"]
    assert new_token != token
    assert (
        client.get(
            f"/api/v1/agent/{device_id}/control",
            headers={"X-Device-Token": new_token},
        ).status_code
        == 200
    )


def test_workstation_enrollment_exchange_syncs_admin_devices_and_decommission():
    lab_id, _lab_name, headers = _create_admin_with_lab("UNIFY-B")
    device_id = f"PC-WSE-{uuid.uuid4().hex[:6]}"

    created = client.post(
        "/api/v1/workstation-enrollments",
        headers=headers,
        json={
            "device_id": device_id,
            "device_name": "Lab B PC",
            "hostname": "LABB-PC",
            "lab_id": lab_id,
        },
    )
    assert created.status_code == 201, created.text
    code = created.json()["enrollment_code"]

    exchanged = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code, "lab_name": lab_id},
    )
    assert exchanged.status_code == 200, exchanged.text
    token = exchanged.json()["device_token"]

    confirmed = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/confirm",
        headers={"X-Device-Token": token},
    )
    assert confirmed.status_code == 200

    # Visible as enrolled in /admin/devices immediately
    managed = client.get("/api/v1/admin/devices", headers=headers).json()
    managed_row = next(row for row in managed if row["device_id"] == device_id)
    assert managed_row["enrolled"] is True

    # Re-enrolling via /admin/devices/enroll is rejected while enrolled
    assert (
        client.post(
            "/api/v1/admin/devices/enroll",
            headers=headers,
            json={
                "device_id": device_id,
                "pc_number": device_id,
                "device_name": "Duplicate Attempt",
                "lab_id": lab_id,
            },
        ).status_code
        == 409
    )

    # Access attempt enforces device credential because has_device_credential sees synced credential
    assert (
        client.post(
            "/api/v1/admin/access-attempt",
            json={"event_id": str(uuid.uuid4()), "device_id": device_id},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/admin/access-attempt",
            headers={"X-Device-Token": token},
            json={"event_id": str(uuid.uuid4()), "device_id": device_id},
        ).status_code
        == 200
    )

    # Decommissioning via /admin/devices revokes enrollment and clears both hashes
    decomm = client.post(f"/api/v1/admin/devices/{device_id}/decommission", headers=headers)
    assert decomm.status_code == 200
    assert decomm.json()["decommissioned_at"] is not None

    with SessionLocal() as db:
        device = db.get(Device, device_id)
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert device is not None
        assert device.credential_hash is None
        assert device.device_token_hash is None
        assert device.decommissioned_at is not None
        assert enrollment is not None
        assert enrollment.status == "REVOKED"

    assert (
        client.get(
            f"/api/v1/agent/{device_id}/control",
            headers={"X-SmartLab-Agent-Token": token},
        ).status_code
        == 401
    )
