from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    Lab,
    WorkstationEnrollment,
)
from backend.app.services.auth import AuthService

_AUTH = AuthService()


def _setup_admin_session(
    username: str,
    role: str,
    labs: list[tuple[str, str]],
) -> tuple[str, dict[str, str]]:
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username=username).first()
        if account is None:
            account = _AUTH.create_account(db, username, "secure admin password 123", role)
        for lab_id, lab_name in labs:
            if db.get(Lab, lab_id) is None:
                db.add(Lab(lab_id=lab_id, name=lab_name, active=True))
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
        _, raw_token = _AUTH.create_session(db, account, "WEB_DASHBOARD")
        db.commit()
        return raw_token, {"Authorization": f"Bearer {raw_token}"}


def test_exchange_rejects_wrong_laboratory_and_wrong_device_without_burning_code():
    _, super_headers = _setup_admin_session(
        "enroll-int-super",
        "SUPER_ADMIN",
        [("ENROLL-LAB-A", "Main Lab A"), ("ENROLL-LAB-B", "Secondary Lab B")],
    )
    client = TestClient(app, base_url="https://testserver")

    device_id = f"PC-INT-{uuid4().hex[:6]}"
    create_resp = client.post(
        "/api/v1/workstation-enrollments",
        headers=super_headers,
        json={
            "device_id": device_id,
            "device_name": "Integrity Workstation",
            "lab_id": "ENROLL-LAB-A",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    code = create_resp.json()["enrollment_code"]

    # Wrong lab_name must be rejected with 403 and must NOT consume the one-time code.
    wrong_lab = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code, "lab_name": "Secondary Lab B"},
    )
    assert wrong_lab.status_code == 403

    empty_lab = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code, "lab_name": "   "},
    )
    assert empty_lab.status_code == 403

    # Wrong device identity must be rejected without burning the real device's code.
    wrong_device = client.post(
        "/api/v1/workstation-enrollments/PC-UNREGISTERED-99/exchange",
        json={"enrollment_code": code, "lab_name": "Main Lab A"},
    )
    assert wrong_device.status_code == 401

    with SessionLocal() as db:
        row = db.get(WorkstationEnrollment, device_id)
        assert row is not None
        assert row.status == "PENDING"
        assert row.enrollment_code_hash is not None

    # Legitimate workstation with matching lab.name exchanges successfully.
    ok_exchange = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code, "lab_name": "Main Lab A"},
    )
    assert ok_exchange.status_code == 200, ok_exchange.text
    raw_token = ok_exchange.json()["device_token"]

    # Token bound to device_id must fail /confirm when used under another device_id.
    wrong_confirm = client.post(
        "/api/v1/workstation-enrollments/PC-WRONG-ID/confirm",
        headers={"X-Device-Token": raw_token},
    )
    assert wrong_confirm.status_code == 403

    ok_confirm = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/confirm",
        headers={"X-Device-Token": raw_token},
    )
    assert ok_confirm.status_code == 200
    assert ok_confirm.json()["status"] == "ACTIVE"

    # Reusing already consumed enrollment credential fails cleanly.
    reused = client.post(
        f"/api/v1/workstation-enrollments/{device_id}/exchange",
        json={"enrollment_code": code, "lab_name": "Main Lab A"},
    )
    assert reused.status_code == 401


def test_ws_enrollment_updates_are_lab_scoped_and_secret_free():
    token_a, headers_a = _setup_admin_session(
        "enroll-ws-lab-a",
        "LAB_ADMIN",
        [("ENROLL-WS-A", "Enrollment WS Lab A")],
    )
    token_b, headers_b = _setup_admin_session(
        "enroll-ws-lab-b",
        "LAB_ADMIN",
        [("ENROLL-WS-B", "Enrollment WS Lab B")],
    )
    https_client = TestClient(app, base_url="https://testserver")
    ws_client = TestClient(app)

    device_a = f"PC-WSA-{uuid4().hex[:6]}"
    device_b = f"PC-WSB-{uuid4().hex[:6]}"

    with (
        ws_client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token_a}"]) as ws_a,
        ws_client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token_b}"]) as ws_b,
    ):
        # 1. Create workstation in Lab A -> Lab A admin sees PENDING, no secret leaked.
        create_a = https_client.post(
            "/api/v1/workstation-enrollments",
            headers=headers_a,
            json={"device_id": device_a, "device_name": "WS A", "lab_id": "ENROLL-WS-A"},
        )
        assert create_a.status_code == 201
        code_a = create_a.json()["enrollment_code"]

        evt_pending = ws_a.receive_json()
        assert evt_pending["type"] == "workstation.enrollment_updated"
        assert evt_pending["device_id"] == device_a
        assert evt_pending["lab_id"] == "ENROLL-WS-A"
        assert evt_pending["data"]["status"] == "PENDING"
        assert evt_pending["data"]["enrolled"] is False
        assert code_a not in json.dumps(evt_pending)
        assert "enrollment_code" not in evt_pending["data"]

        # 2. Exchange in Lab A -> Lab A admin sees ENROLLING, raw token never leaked.
        ex_a = https_client.post(
            f"/api/v1/workstation-enrollments/{device_a}/exchange",
            json={"enrollment_code": code_a, "lab_name": "ENROLL-WS-A"},
        )
        assert ex_a.status_code == 200
        tok_a = ex_a.json()["device_token"]

        evt_enrolling = ws_a.receive_json()
        assert evt_enrolling["type"] == "workstation.enrollment_updated"
        assert evt_enrolling["data"]["status"] == "ENROLLING"
        assert evt_enrolling["data"]["enrolled"] is True
        assert tok_a not in json.dumps(evt_enrolling)
        assert "device_token" not in evt_enrolling["data"]

        # 3. Confirm in Lab A -> Lab A admin sees ACTIVE.
        conf_a = https_client.post(
            f"/api/v1/workstation-enrollments/{device_a}/confirm",
            headers={"X-Device-Token": tok_a},
        )
        assert conf_a.status_code == 200
        evt_active = ws_a.receive_json()
        assert evt_active["data"]["status"] == "ACTIVE"
        assert evt_active["data"]["enrolled"] is True

        # 4. Revoke token in Lab A -> Lab A admin sees REVOKED.
        rev_a = https_client.post(
            f"/api/v1/devices/{device_a}/token/revoke",
            headers=headers_a,
        )
        assert rev_a.status_code == 200
        evt_revoked = ws_a.receive_json()
        assert evt_revoked["data"]["status"] == "REVOKED"
        assert evt_revoked["data"]["enrolled"] is False

        # 5. Create workstation in Lab B -> only Lab B sees it; Lab A never receives Lab B event.
        create_b = https_client.post(
            "/api/v1/workstation-enrollments",
            headers=headers_b,
            json={"device_id": device_b, "device_name": "WS B", "lab_id": "ENROLL-WS-B"},
        )
        assert create_b.status_code == 201
        evt_b = ws_b.receive_json()
        assert evt_b["device_id"] == device_b
        assert evt_b["lab_id"] == "ENROLL-WS-B"

        ws_a.send_text("ping")
        assert ws_a.receive_text() == "pong"


def test_expired_enrollment_broadcasts_failed_and_rejects_exchange():
    token_a, headers_a = _setup_admin_session(
        "enroll-exp-admin",
        "SUPER_ADMIN",
        [("ENROLL-EXP-LAB", "Expired Test Lab")],
    )
    https_client = TestClient(app, base_url="https://testserver")
    ws_client = TestClient(app)

    device_id = f"PC-EXP-{uuid4().hex[:6]}"
    create_resp = https_client.post(
        "/api/v1/workstation-enrollments",
        headers=headers_a,
        json={"device_id": device_id, "device_name": "Expired PC", "lab_id": "ENROLL-EXP-LAB"},
    )
    assert create_resp.status_code == 201
    code = create_resp.json()["enrollment_code"]

    with SessionLocal() as db:
        row = db.get(WorkstationEnrollment, device_id)
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    with ws_client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token_a}"]) as ws:
        expired_resp = https_client.post(
            f"/api/v1/workstation-enrollments/{device_id}/exchange",
            json={"enrollment_code": code, "lab_name": "Expired Test Lab"},
        )
        assert expired_resp.status_code == 410
        evt_failed = ws.receive_json()
        assert evt_failed["type"] == "workstation.enrollment_updated"
        assert evt_failed["device_id"] == device_id
        assert evt_failed["data"]["status"] == "FAILED"
