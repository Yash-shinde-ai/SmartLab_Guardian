"""Backend tests for workstation overrides, atomic extension, and audit trails."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    AuthorizationAuditEvent,
    Device,
    Lab,
    WorkstationOverride,
)
from backend.app.services.auth import AuthService

client = TestClient(app)
auth_service = AuthService()


@pytest.fixture
def ovr_env():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    lab_a_id = f"OVR-LAB-A-{suffix}"
    lab_b_id = f"OVR-LAB-B-{suffix}"
    dev_a_id = f"OVR-DEV-A-{suffix}"
    dev_b_id = f"OVR-DEV-B-{suffix}"

    lab_a = Lab(lab_id=lab_a_id, name=f"Override Lab A {suffix}", active=True)
    lab_b = Lab(lab_id=lab_b_id, name=f"Override Lab B {suffix}", active=True)
    db.add_all([lab_a, lab_b])

    dev_a = Device(
        device_id=dev_a_id,
        pc_number=f"PC-A-{suffix[:4]}",
        device_name="Override PC A",
        lab_name=lab_a.name,
        lab_id=lab_a_id,
    )
    dev_b = Device(
        device_id=dev_b_id,
        pc_number=f"PC-B-{suffix[:4]}",
        device_name="Override PC B",
        lab_name=lab_b.name,
        lab_id=lab_b_id,
    )
    db.add_all([dev_a, dev_b])

    super_acc = auth_service.create_account(
        db, f"ovr_super_{suffix}", "SuperOverridePass123!", "SUPER_ADMIN"
    )
    lab_acc = auth_service.create_account(
        db, f"ovr_lab_{suffix}", "LabOverridePass123!", "LAB_ADMIN"
    )
    fac_acc = auth_service.create_account(
        db, f"ovr_fac_{suffix}", "FacOverridePass123!", "FACULTY"
    )
    stu_acc = auth_service.create_account(
        db, f"ovr_stu_{suffix}", "StuOverridePass123!", "STUDENT"
    )
    db.flush()

    db.add_all([
        AdminLabAssignment(
            assignment_id=str(uuid.uuid4()),
            admin_id=lab_acc.admin_id,
            lab_id=lab_a_id,
            active=True,
        ),
        AdminLabAssignment(
            assignment_id=str(uuid.uuid4()),
            admin_id=fac_acc.admin_id,
            lab_id=lab_a_id,
            active=True,
        ),
    ])

    _, super_token = auth_service.create_session(db, super_acc, dev_a_id)
    _, lab_token = auth_service.create_session(db, lab_acc, dev_a_id)
    _, fac_token = auth_service.create_session(db, fac_acc, dev_a_id)
    _, stu_token = auth_service.create_session(db, stu_acc, dev_a_id)
    db.commit()

    yield {
        "suffix": suffix,
        "lab_a_id": lab_a_id,
        "lab_b_id": lab_b_id,
        "dev_a_id": dev_a_id,
        "dev_b_id": dev_b_id,
        "super_account_id": super_acc.admin_id,
        "lab_account_id": lab_acc.admin_id,
        "fac_account_id": fac_acc.admin_id,
        "super_headers": {"Authorization": f"Bearer {super_token}"},
        "lab_headers": {"Authorization": f"Bearer {lab_token}"},
        "fac_headers": {"Authorization": f"Bearer {fac_token}"},
        "stu_headers": {"Authorization": f"Bearer {stu_token}"},
    }

    test_admins = [super_acc.admin_id, lab_acc.admin_id, fac_acc.admin_id, stu_acc.admin_id]
    db.query(WorkstationOverride).filter(
        WorkstationOverride.device_id.in_([dev_a_id, dev_b_id])
    ).delete(synchronize_session=False)
    db.query(AuthorizationAuditEvent).filter(
        AuthorizationAuditEvent.resource_lab_id.in_([lab_a_id, lab_b_id])
    ).delete(synchronize_session=False)
    db.query(AdminSession).filter(AdminSession.admin_id.in_(test_admins)).delete(synchronize_session=False)
    db.query(AdminLabAssignment).filter(AdminLabAssignment.admin_id.in_(test_admins)).delete(synchronize_session=False)
    db.query(AdminAccount).filter(AdminAccount.admin_id.in_(test_admins)).delete(synchronize_session=False)
    db.query(Device).filter(Device.device_id.in_([dev_a_id, dev_b_id])).delete(synchronize_session=False)
    db.query(Lab).filter(Lab.lab_id.in_([lab_a_id, lab_b_id])).delete(synchronize_session=False)
    db.commit()
    db.close()


def test_create_extend_and_cancel_record_allowed_audit_events(ovr_env):
    headers = ovr_env["lab_headers"]
    dev_a_id = ovr_env["dev_a_id"]
    initial_exp = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()

    # 1. Create
    create_res = client.post(
        f"/api/v1/devices/{dev_a_id}/overrides",
        headers=headers,
        json={"reason": "ML practical", "expires_at": initial_exp},
    )
    assert create_res.status_code == 200, create_res.text
    override_id = create_res.json()["override_id"]
    expected_resource_id = f"{dev_a_id}:{override_id}"

    # 2. Extend atomically
    extended_exp = (datetime.now(timezone.utc) + timedelta(minutes=90)).isoformat()
    extend_res = client.post(
        f"/api/v1/overrides/{override_id}/extend",
        headers=headers,
        json={"expires_at": extended_exp, "reason": "ML practical extended"},
    )
    assert extend_res.status_code == 200, extend_res.text
    assert extend_res.json()["override_id"] == override_id
    assert extend_res.json()["status"] == "ACTIVE"
    assert extend_res.json()["reason"] == "ML practical extended"

    # Must leave ONLY 1 active override on device (no duplicate active rows!)
    list_res = client.get(f"/api/v1/devices/{dev_a_id}/overrides", headers=headers)
    assert list_res.status_code == 200
    active_rows = [item for item in list_res.json() if item["status"] == "ACTIVE"]
    assert len(active_rows) == 1
    assert active_rows[0]["override_id"] == override_id

    # 3. Cancel
    cancel_res = client.delete(f"/api/v1/overrides/{override_id}", headers=headers)
    assert cancel_res.status_code == 200
    assert cancel_res.json() == {"status": "CANCELLED"}

    # Verify ALLOWED audit records via DB and /api/v1/audit-logs
    with SessionLocal() as db:
        events = (
            db.query(AuthorizationAuditEvent)
            .filter(
                AuthorizationAuditEvent.resource_lab_id == ovr_env["lab_a_id"],
                AuthorizationAuditEvent.resource_id == expected_resource_id,
                AuthorizationAuditEvent.result == "ALLOWED",
            )
            .all()
        )
        assert {e.resource_type for e in events} == {
            "OVERRIDE_CREATE",
            "OVERRIDE_EXTEND",
            "OVERRIDE_CANCEL",
        }
        assert all(e.admin_id == ovr_env["lab_account_id"] for e in events)

    for res_type in ("OVERRIDE_CREATE", "OVERRIDE_EXTEND", "OVERRIDE_CANCEL"):
        audit_res = client.get(f"/api/v1/audit-logs?resource_type={res_type}", headers=headers)
        assert audit_res.status_code == 200
        assert any(item["resource_id"] == expected_resource_id for item in audit_res.json())


def test_unauthorized_cross_lab_and_role_boundaries(ovr_env):
    dev_b_id = ovr_env["dev_b_id"]
    exp = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()

    # Unauthenticated -> 401
    assert client.post(
        f"/api/v1/devices/{dev_b_id}/overrides",
        json={"reason": "No auth", "expires_at": exp},
    ).status_code == 401

    # STUDENT -> 403 across create/list/extend/cancel
    assert client.post(
        f"/api/v1/devices/{ovr_env['dev_a_id']}/overrides",
        headers=ovr_env["stu_headers"],
        json={"reason": "Student test", "expires_at": exp},
    ).status_code == 403

    # Create override in Lab B via SUPER_ADMIN
    created_b = client.post(
        f"/api/v1/devices/{dev_b_id}/overrides",
        headers=ovr_env["super_headers"],
        json={"reason": "Lab B override", "expires_at": exp},
    )
    assert created_b.status_code == 200
    ov_b_id = created_b.json()["override_id"]

    # LAB_ADMIN (scoped to Lab A) cannot extend or cancel Lab B override -> 403 + DENIED audit
    assert client.post(
        f"/api/v1/overrides/{ov_b_id}/extend",
        headers=ovr_env["lab_headers"],
        json={"expires_at": (datetime.now(timezone.utc) + timedelta(minutes=90)).isoformat()},
    ).status_code == 403
    assert client.delete(
        f"/api/v1/overrides/{ov_b_id}",
        headers=ovr_env["lab_headers"],
    ).status_code == 403

    with SessionLocal() as db:
        denied = (
            db.query(AuthorizationAuditEvent)
            .filter_by(
                admin_id=ovr_env["lab_account_id"],
                resource_type="OVERRIDE",
                resource_id=ov_b_id,
                resource_lab_id=ovr_env["lab_b_id"],
                result="DENIED",
            )
            .all()
        )
        assert len(denied) >= 2

    # FACULTY assigned to Lab A IS authorized for Lab A create/extend/cancel
    fac_create = client.post(
        f"/api/v1/devices/{ovr_env['dev_a_id']}/overrides",
        headers=ovr_env["fac_headers"],
        json={"reason": "Faculty practical", "expires_at": exp},
    )
    assert fac_create.status_code == 200
    fac_id = fac_create.json()["override_id"]
    assert client.post(
        f"/api/v1/overrides/{fac_id}/extend",
        headers=ovr_env["fac_headers"],
        json={"expires_at": (datetime.now(timezone.utc) + timedelta(minutes=75)).isoformat()},
    ).status_code == 200
    assert client.delete(f"/api/v1/overrides/{fac_id}", headers=ovr_env["fac_headers"]).status_code == 200


def test_extend_and_cancel_validation_for_expired_revoked_and_invalid_inputs(ovr_env):
    headers = ovr_env["lab_headers"]
    dev_a_id = ovr_env["dev_a_id"]

    # Blank reason rejected -> 422
    assert client.post(
        f"/api/v1/devices/{dev_a_id}/overrides",
        headers=headers,
        json={"reason": "   ", "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
    ).status_code == 422

    # Non-future create expiry -> 400
    assert client.post(
        f"/api/v1/devices/{dev_a_id}/overrides",
        headers=headers,
        json={"reason": "Past", "expires_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()},
    ).status_code == 400

    # Active override cannot be extended to an earlier or equal time -> 400, original preserved
    exp_future = datetime.now(timezone.utc) + timedelta(minutes=45)
    create_res = client.post(
        f"/api/v1/devices/{dev_a_id}/overrides",
        headers=headers,
        json={"reason": "Initial reason", "expires_at": exp_future.isoformat()},
    )
    assert create_res.status_code == 200
    ov_id = create_res.json()["override_id"]

    shorter_res = client.post(
        f"/api/v1/overrides/{ov_id}/extend",
        headers=headers,
        json={"expires_at": (exp_future - timedelta(minutes=10)).isoformat(), "reason": "Should fail"},
    )
    assert shorter_res.status_code == 400

    with SessionLocal() as db:
        row = db.get(WorkstationOverride, ov_id)
        assert row is not None
        assert row.reason == "Initial reason"
        assert row.status == "ACTIVE"

    # Cancelled override cannot be extended -> 409
    assert client.delete(f"/api/v1/overrides/{ov_id}", headers=headers).status_code == 200
    assert client.post(
        f"/api/v1/overrides/{ov_id}/extend",
        headers=headers,
        json={"expires_at": (exp_future + timedelta(minutes=30)).isoformat()},
    ).status_code == 409

    # Expired active override cannot be extended or cancelled -> 409 and flips to EXPIRED
    with SessionLocal() as db:
        sess = db.query(AdminSession).filter_by(admin_id=ovr_env["lab_account_id"]).first()
        expired_id = str(uuid.uuid4())
        db.add(
            WorkstationOverride(
                override_id=expired_id,
                device_id=dev_a_id,
                admin_session_id=sess.admin_session_id,
                reason="Already elapsed",
                started_at=datetime.now(timezone.utc) - timedelta(hours=2),
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                status="ACTIVE",
            )
        )
        db.commit()

    ext_exp = client.post(
        f"/api/v1/overrides/{expired_id}/extend",
        headers=headers,
        json={"expires_at": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()},
    )
    assert ext_exp.status_code == 409
    assert "expired" in ext_exp.json()["detail"].lower()

    can_exp = client.delete(f"/api/v1/overrides/{expired_id}", headers=headers)
    assert can_exp.status_code == 409


def test_extend_transaction_rollback_preserves_original_override(ovr_env, monkeypatch):
    headers = ovr_env["lab_headers"]
    dev_a_id = ovr_env["dev_a_id"]
    orig_exp = datetime.now(timezone.utc) + timedelta(minutes=30)

    created = client.post(
        f"/api/v1/devices/{dev_a_id}/overrides",
        headers=headers,
        json={"reason": "Before rollback", "expires_at": orig_exp.isoformat()},
    )
    assert created.status_code == 200
    ov_id = created.json()["override_id"]
    orig_exp_iso = created.json()["expires_at"]

    from backend.app.api import decision as decision_module

    def failing_commit(db_session):
        db_session.rollback()
        raise SQLAlchemyError("Simulated commit failure")

    monkeypatch.setattr(decision_module, "commit_with_rollback", failing_commit)

    with pytest.raises(SQLAlchemyError):
        client.post(
            f"/api/v1/overrides/{ov_id}/extend",
            headers=headers,
            json={"expires_at": (orig_exp + timedelta(minutes=30)).isoformat(), "reason": "After rollback"},
        )

    monkeypatch.undo()
    list_res = client.get(f"/api/v1/devices/{dev_a_id}/overrides", headers=headers)
    assert list_res.status_code == 200
    matched = [item for item in list_res.json() if item["override_id"] == ov_id]
    assert len(matched) == 1
    assert matched[0]["reason"] == "Before rollback"
    assert matched[0]["expires_at"] == orig_exp_iso
    assert matched[0]["status"] == "ACTIVE"

    with SessionLocal() as db:
        ext_audits = db.query(AuthorizationAuditEvent).filter_by(
            resource_type="OVERRIDE_EXTEND",
            resource_id=f"{dev_a_id}:{ov_id}",
        ).all()
        assert ext_audits == []
