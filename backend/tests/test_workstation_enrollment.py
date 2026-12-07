from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    AuthorizationAuditEvent,
    Device,
    Lab,
    PCTelemetry,
    WorkstationEnrollment,
)
from backend.app.services.auth import AuthService

_auth_service = AuthService()


def _admin_headers(role: str, labs: list[str] | None = None) -> dict[str, str]:
    username = f"workstation-enroll-{uuid4().hex[:10]}"
    with SessionLocal() as db:
        account = _auth_service.create_account(
            db,
            username,
            "test-only enrollment password",
            role,
        )
        for lab_id in labs or []:
            if db.get(Lab, lab_id) is None:
                db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
                db.flush()
            db.add(
                AdminLabAssignment(
                    assignment_id=str(uuid4()),
                    admin_id=account.admin_id,
                    lab_id=lab_id,
                    active=True,
                )
            )
        _, token = _auth_service.create_session(db, account, "WEB_DASHBOARD")
        db.commit()
        return {"Authorization": f"Bearer {token}"}


def _create_request(device_id: str, lab_id: str) -> dict[str, str]:
    return {
        "device_id": device_id,
        "device_name": f"Workstation {device_id}",
        "lab_id": lab_id,
    }


def _create_workstation(
    client: TestClient,
    headers: dict[str, str],
    device_id: str,
    lab_id: str,
):
    return client.post(
        "/api/v1/workstation-enrollments",
        json=_create_request(device_id, lab_id),
        headers=headers,
    )


def test_admin_create_issues_only_a_one_time_code_and_persists_canonical_lab():
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"ENROLL-LAB-{uuid4().hex[:8]}"
    device_id = f"ENROLL-PC-{uuid4().hex[:8]}"
    headers = _admin_headers("LAB_ADMIN", [lab_id])

    response = _create_workstation(client, headers, device_id, lab_id)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "PENDING"
    assert len(body["enrollment_code"]) >= 40
    assert "device_token" not in body
    assert response.headers["cache-control"] == "no-store, private"
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert device is not None
        assert device.lab_id == lab_id
        assert device.device_token_hash is None
        assert enrollment is not None
        assert enrollment.status == "PENDING"
        assert enrollment.lab_id == lab_id
        assert enrollment.enrollment_code_hash != body["enrollment_code"]
        assert body["enrollment_code"] not in enrollment.enrollment_code_hash


def test_duplicate_ids_and_unauthorized_or_cross_lab_creation_are_rejected():
    client = TestClient(app, base_url="https://testserver")
    lab_a = f"ENROLL-A-{uuid4().hex[:8]}"
    lab_b = f"ENROLL-B-{uuid4().hex[:8]}"
    lab_admin = _admin_headers("LAB_ADMIN", [lab_a])
    faculty = _admin_headers("FACULTY", [lab_a])
    super_admin = _admin_headers("SUPER_ADMIN")
    device_id = f"ENROLL-PC-{uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_b, name=lab_b, active=True))
        db.commit()

    assert _create_workstation(client, {}, device_id, lab_a).status_code == 401
    assert _create_workstation(client, faculty, device_id, lab_a).status_code == 403
    assert _create_workstation(client, lab_admin, device_id, lab_b).status_code == 403
    assert _create_workstation(client, lab_admin, device_id, lab_a).status_code == 201
    assert _create_workstation(client, lab_admin, device_id, lab_a).status_code == 409

    super_lab_id = f"SUPER-ENROLL-{uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=super_lab_id, name=super_lab_id, active=True))
        db.commit()
    super_device_id = f"SUPER-PC-{uuid4().hex[:8]}"
    super_response = _create_workstation(client, super_admin, super_device_id, super_lab_id)
    assert super_response.status_code == 201
    assert super_response.json()["lab_id"] == super_lab_id


def test_agent_exchange_is_bound_to_device_single_use_and_confirmed_by_device_token():
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"EXCHANGE-LAB-{uuid4().hex[:8]}"
    headers = _admin_headers("SUPER_ADMIN")
    device_id = f"EXCHANGE-PC-{uuid4().hex[:8]}"
    other_device_id = f"OTHER-PC-{uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()
    issue = _create_workstation(client, headers, device_id, lab_id)
    code = issue.json()["enrollment_code"]

    assert client.post(
        f"/api/v1/workstation-enrollments/{other_device_id}/exchange",
        json={"enrollment_code": code},
    ).status_code == 401
    exchange = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code},
    )
    assert exchange.status_code == 200
    token = exchange.json()["device_token"]
    assert token
    assert exchange.json()["status"] == "ENROLLING"
    assert exchange.headers["cache-control"] == "no-store, private"
    assert client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code},
    ).status_code == 401
    assert client.post(
        f"/api/v1/workstation-enrollments/{device_id}/confirm",
        headers={"X-Device-Token": token},
    ).json()["status"] == "ACTIVE"
    heartbeat = client.post(
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id, "status": "active"},
        headers={"X-Device-Token": token},
    )
    assert heartbeat.status_code == 200

    with SessionLocal() as db:
        device = db.get(Device, device_id)
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert device is not None and device.device_token_hash is not None
        assert token not in device.device_token_hash
        assert enrollment is not None and enrollment.status == "ACTIVE"
        assert enrollment.enrollment_code_hash is None


def test_wrong_device_token_cannot_confirm_another_workstation():
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"BIND-LAB-{uuid4().hex[:8]}"
    admin = _admin_headers("SUPER_ADMIN")
    first_id = f"BIND-PC-A-{uuid4().hex[:8]}"
    second_id = f"BIND-PC-B-{uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()
    first = _create_workstation(client, admin, first_id, lab_id).json()
    second = _create_workstation(client, admin, second_id, lab_id).json()
    token = client.post(
        f"/api/v1/workstation-enrollments/{first_id}/exchange",
        json={"enrollment_code": first["enrollment_code"]},
    ).json()["device_token"]
    client.post(
        f"/api/v1/workstation-enrollments/{second_id}/exchange",
        json={"enrollment_code": second["enrollment_code"]},
    )

    response = client.post(
        f"/api/v1/workstation-enrollments/{second_id}/confirm",
        headers={"X-Device-Token": token},
    )
    assert response.status_code == 403
    with SessionLocal() as db:
        second_enrollment = db.get(WorkstationEnrollment, second_id)
        assert second_enrollment is not None
        assert second_enrollment.status == "ENROLLING"


def test_expired_code_fails_and_admin_retry_replaces_it():
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"RETRY-LAB-{uuid4().hex[:8]}"
    device_id = f"RETRY-PC-{uuid4().hex[:8]}"
    headers = _admin_headers("SUPER_ADMIN")
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()
    initial = _create_workstation(client, headers, device_id, lab_id).json()
    with SessionLocal() as db:
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert enrollment is not None
        enrollment.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    expired = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": initial["enrollment_code"]},
    )
    assert expired.status_code == 410
    listed = client.get("/api/v1/workstation-enrollments", headers=headers)
    assert next(item for item in listed.json() if item["device_id"] == device_id)["status"] == "FAILED"

    retry = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/retry",
        headers=headers,
    )
    assert retry.status_code == 200
    retry_code = retry.json()["enrollment_code"]
    assert retry_code != initial["enrollment_code"]
    assert client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": initial["enrollment_code"]},
    ).status_code == 401
    assert client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": retry_code},
    ).status_code == 200


def test_existing_registration_cannot_bypass_pending_enrollment(monkeypatch):
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"BYPASS-LAB-{uuid4().hex[:8]}"
    device_id = f"BYPASS-PC-{uuid4().hex[:8]}"
    headers = _admin_headers("SUPER_ADMIN")
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()
    assert _create_workstation(client, headers, device_id, lab_id).status_code == 201
    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", "isolated-test-enrollment-key")

    response = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Unauthorized replacement",
            "lab_name": lab_id,
        },
        headers={"X-Enrollment-Key": "isolated-test-enrollment-key"},
    )
    assert response.status_code == 409
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert device is not None and device.device_token_hash is None
        assert enrollment is not None and enrollment.status == "PENDING"


def test_secret_enrollment_endpoints_require_https_outside_loopback():
    client = TestClient(app)
    headers = _admin_headers("SUPER_ADMIN")
    device_id = f"HTTP-PC-{uuid4().hex[:8]}"
    response = _create_workstation(client, headers, device_id, "ANY-LAB")
    assert response.status_code == 426
    with SessionLocal() as db:
        assert db.get(Device, device_id) is None


def test_lab_admin_cannot_list_or_retry_another_labs_workstation():
    client = TestClient(app, base_url="https://testserver")
    lab_a = f"SCOPE-A-{uuid4().hex[:8]}"
    lab_b = f"SCOPE-B-{uuid4().hex[:8]}"
    lab_admin = _admin_headers("LAB_ADMIN", [lab_a])
    super_admin = _admin_headers("SUPER_ADMIN")
    with SessionLocal() as db:
        if db.get(Lab, lab_b) is None:
            db.add(Lab(lab_id=lab_b, name=lab_b, active=True))
        db.commit()
    device_id = f"SCOPE-PC-{uuid4().hex[:8]}"
    issue = _create_workstation(client, super_admin, device_id, lab_b)
    assert issue.status_code == 201

    listed = client.get("/api/v1/workstation-enrollments", headers=lab_admin)
    assert all(item["device_id"] != device_id for item in listed.json())
    retry = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/retry",
        headers=lab_admin,
    )
    assert retry.status_code == 403
    with SessionLocal() as db:
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert enrollment is not None
        assert enrollment.status == "PENDING"


def test_token_revocation_invalidates_a_pending_enrollment_code():
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"REVOKE-LAB-{uuid4().hex[:8]}"
    device_id = f"REVOKE-PC-{uuid4().hex[:8]}"
    headers = _admin_headers("SUPER_ADMIN")
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()
    issue = _create_workstation(client, headers, device_id, lab_id).json()

    revoked = client.post(
        f"/api/v1/devices/{device_id}/token/revoke",
        headers=headers,
    )
    assert revoked.status_code == 200
    replay = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": issue["enrollment_code"]},
    )
    assert replay.status_code == 401
    with SessionLocal() as db:
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert enrollment is not None
        assert enrollment.status == "REVOKED"
        assert enrollment.enrollment_code_hash is None


def test_workstation_update_enforces_source_and_destination_lab_access():
    client = TestClient(app, base_url="https://testserver")
    lab_a = f"UPDATE-A-{uuid4().hex[:8]}"
    lab_b = f"UPDATE-B-{uuid4().hex[:8]}"
    device_id = f"UPDATE-PC-{uuid4().hex[:8]}"
    lab_admin = _admin_headers("LAB_ADMIN", [lab_a])
    super_admin = _admin_headers("SUPER_ADMIN")
    with SessionLocal() as db:
        if db.get(Lab, lab_b) is None:
            db.add(Lab(lab_id=lab_b, name=lab_b, active=True))
        db.commit()

    assert _create_workstation(client, lab_admin, device_id, lab_a).status_code == 201
    rename = client.put(
        f"/api/v1/workstation-enrollments/{device_id}",
        json={
            "device_name": "Updated workstation",
            "hostname": "DESKTOP-UPDATE",
            "details": "Window-side station",
            "lab_id": lab_a,
        },
        headers=lab_admin,
    )
    assert rename.status_code == 200
    assert rename.json()["device_name"] == "Updated workstation"
    assert rename.json()["hostname"] == "DESKTOP-UPDATE"
    assert rename.json()["details"] == "Window-side station"

    denied_transfer = client.put(
        f"/api/v1/workstation-enrollments/{device_id}",
        json={
            "device_name": "Updated workstation",
            "hostname": "DESKTOP-UPDATE",
            "details": "Window-side station",
            "lab_id": lab_b,
        },
        headers=lab_admin,
    )
    assert denied_transfer.status_code == 403
    pending_transfer = client.put(
        f"/api/v1/workstation-enrollments/{device_id}",
        json={
            "device_name": "Updated workstation",
            "hostname": "DESKTOP-UPDATE",
            "details": "Window-side station",
            "lab_id": lab_b,
        },
        headers=super_admin,
    )
    assert pending_transfer.status_code == 409

    assert client.post(
        f"/api/v1/devices/{device_id}/token/revoke",
        headers=super_admin,
    ).status_code == 200
    transfer = client.put(
        f"/api/v1/workstation-enrollments/{device_id}",
        json={
            "device_name": "Moved workstation",
            "hostname": "DESKTOP-UPDATE",
            "details": "Window-side station",
            "lab_id": lab_b,
        },
        headers=super_admin,
    )
    assert transfer.status_code == 200
    assert transfer.json()["lab_id"] == lab_b
    dashboard_device = client.get(
        f"/api/v1/devices/{device_id}",
        headers=super_admin,
    )
    assert dashboard_device.status_code == 200
    assert dashboard_device.json()["hostname"] == "DESKTOP-UPDATE"
    assert dashboard_device.json()["details"] == "Window-side station"
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        enrollment = db.get(WorkstationEnrollment, device_id)
        assert device is not None and device.device_name == "Moved workstation"
        assert device.hostname == "DESKTOP-UPDATE"
        assert device.details == "Window-side station"
        assert enrollment is not None and enrollment.lab_id == lab_b
        audit_types = {
            event.resource_type
            for event in db.query(AuthorizationAuditEvent)
            .filter(AuthorizationAuditEvent.resource_id == device_id)
            .all()
        }
        assert "WORKSTATION_UPDATE" in audit_types
        assert "WORKSTATION_LAB_ASSIGNMENT" in audit_types


def test_decommission_revokes_credentials_and_preserves_device_history():
    client = TestClient(app, base_url="https://testserver")
    lab_id = f"DECOM-LAB-{uuid4().hex[:8]}"
    device_id = f"DECOM-PC-{uuid4().hex[:8]}"
    headers = _admin_headers("SUPER_ADMIN")
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()

    issue = _create_workstation(client, headers, device_id, lab_id).json()
    exchange = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": issue["enrollment_code"]},
    )
    assert exchange.status_code == 200
    device_token = exchange.json()["device_token"]
    assert client.post(
        f"/api/v1/workstation-enrollments/{device_id}/confirm",
        headers={"X-Device-Token": device_token},
    ).status_code == 200
    managed_metadata = client.put(
        f"/api/v1/workstation-enrollments/{device_id}",
        json={
            "device_name": "Managed workstation",
            "hostname": "ADMIN-HOSTNAME",
            "details": "Managed notes",
            "lab_id": lab_id,
        },
        headers=headers,
    )
    assert managed_metadata.status_code == 200
    self_registration = client.post(
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": "Agent-reported name",
            "lab_name": lab_id,
        },
        headers={"X-Device-Token": device_token},
    )
    assert self_registration.status_code == 200

    with SessionLocal() as db:
        device = db.get(Device, device_id)
        assert device is not None and device.device_name == "Managed workstation"
        assert device.hostname == "ADMIN-HOSTNAME"
        assert device.details == "Managed notes"
        db.add(PCTelemetry(
            event_id=str(uuid4()),
            device_id=device_id,
            collected_at=datetime.now(timezone.utc),
            cpu_percent=10,
            memory_percent=20,
            disk_percent=30,
            bytes_sent=40,
            bytes_received=50,
            uptime_seconds=60,
        ))
        db.commit()

    assert client.delete(
        f"/api/v1/workstation-enrollments/{device_id}",
    ).status_code == 401
    foreign_lab_admin = _admin_headers("LAB_ADMIN", [f"OTHER-LAB-{uuid4().hex[:8]}"])
    assert client.delete(
        f"/api/v1/workstation-enrollments/{device_id}",
        headers=foreign_lab_admin,
    ).status_code == 403
    response = client.delete(
        f"/api/v1/workstation-enrollments/{device_id}",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "DECOMMISSIONED"
    assert "device_token" not in response.json()
    assert all(
        item["device_id"] != device_id
        for item in client.get("/api/v1/workstation-enrollments", headers=headers).json()
    )
    assert all(
        item["device_id"] != device_id
        for item in client.get("/api/v1/devices", headers=headers).json()
    )
    assert client.post(
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id, "status": "active"},
        headers={"X-Device-Token": device_token},
    ).status_code == 401
    assert client.post(
        f"/api/v1/workstation-enrollments/{device_id}/retry",
        headers=headers,
    ).status_code == 410
    assert _create_workstation(client, headers, device_id, lab_id).status_code == 409

    with SessionLocal() as db:
        device = db.get(Device, device_id)
        enrollment = db.get(WorkstationEnrollment, device_id)
        telemetry = db.query(PCTelemetry).filter_by(device_id=device_id).one()
        assert device is not None
        assert device.decommissioned_at is not None
        assert device.device_token_hash is None
        assert enrollment is not None and enrollment.status == "REVOKED"
        assert telemetry.event_id
        audit_types = {
            event.resource_type
            for event in db.query(AuthorizationAuditEvent)
            .filter(AuthorizationAuditEvent.resource_id == device_id)
            .all()
        }
        assert "WORKSTATION_DECOMMISSION" in audit_types
        assert "DEVICE_TOKEN_REVOKE" in audit_types
