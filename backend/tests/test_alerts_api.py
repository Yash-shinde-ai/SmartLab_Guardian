import uuid
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.database import SessionLocal
from backend.app.models.models import AdminAccount, AdminLabAssignment, AdminSession, Alert, Device, Lab
from backend.app.services.auth import AuthService
from backend.app.services.connection_manager import manager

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
    legacy_dev_id = f"DEV-LEGACY-{suffix}"
    unknown_lab_dev_id = f"DEV-UNKNOWN-LAB-{suffix}"

    lab1 = Lab(lab_id=lab1_id, name=f"Alert Lab 1 {suffix}", active=True)
    lab2 = Lab(lab_id=lab2_id, name=f"Alert Lab 2 {suffix}", active=True)
    db.add_all([lab1, lab2])

    dev1 = Device(device_id=dev1_id, pc_number="PC-01", device_name="Workstation 1", lab_name=lab1.name, lab_id=lab1_id)
    dev2 = Device(device_id=dev2_id, pc_number="PC-02", device_name="Workstation 2", lab_name=lab2.name, lab_id=lab2_id)
    legacy_dev = Device(
        device_id=legacy_dev_id,
        pc_number="PC-LEGACY",
        device_name="Legacy Workstation",
        lab_name=lab1.name,
        lab_id=None,
    )
    unknown_lab_dev = Device(
        device_id=unknown_lab_dev_id,
        pc_number="PC-UNKNOWN-LAB",
        device_name="Workstation with unknown lab",
        lab_name=f"Missing Lab {suffix}",
        lab_id=None,
    )
    db.add_all([dev1, dev2, legacy_dev, unknown_lab_dev])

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
    legacy_alert = Alert(
        alert_id=f"alt-legacy-{suffix}",
        device_id=legacy_dev_id,
        lab_id=None,
        title="Legacy unscoped alert",
        description="The associated legacy device has a valid lab name.",
        severity="WARNING",
        category="Legacy",
        status="OPEN",
        source="Legacy Device",
        created_at=datetime.now(timezone.utc),
    )
    cross_lab_legacy_alert = Alert(
        alert_id=f"alt-legacy-cross-lab-{suffix}",
        device_id=dev2_id,
        lab_id=None,
        title="Legacy cross-lab alert",
        description="The associated device belongs to another lab.",
        severity="WARNING",
        category="Legacy",
        status="OPEN",
        source="Legacy Device",
        created_at=datetime.now(timezone.utc),
    )
    unresolved_legacy_alert = Alert(
        alert_id=f"alt-legacy-unknown-lab-{suffix}",
        device_id=unknown_lab_dev_id,
        lab_id=None,
        title="Legacy alert with unknown lab",
        description="The associated device has no resolvable lab relationship.",
        severity="WARNING",
        category="Legacy",
        status="OPEN",
        source="Legacy Device",
        created_at=datetime.now(timezone.utc),
    )
    db.add_all([alert1, alert2, legacy_alert, cross_lab_legacy_alert, unresolved_legacy_alert])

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
        "legacy_dev_id": legacy_dev_id,
        "unknown_lab_dev_id": unknown_lab_dev_id,
        "alert1_id": alert1.alert_id,
        "alert2_id": alert2.alert_id,
        "legacy_alert_id": legacy_alert.alert_id,
        "cross_lab_legacy_alert_id": cross_lab_legacy_alert.alert_id,
        "unresolved_legacy_alert_id": unresolved_legacy_alert.alert_id,
    }

    yield context

    # Teardown
    test_device_ids = [dev1_id, dev2_id, legacy_dev_id, unknown_lab_dev_id]
    db.query(Alert).filter(Alert.device_id.in_(test_device_ids)).delete(synchronize_session=False)
    db.query(Alert).filter(Alert.lab_id.in_([lab1_id, lab2_id])).delete(synchronize_session=False)
    db.query(Alert).filter(Alert.title == f"System-wide alert {suffix}").delete(synchronize_session=False)
    db.query(AdminSession).filter(AdminSession.admin_id.in_([super_account.admin_id, lab_account.admin_id])).delete(synchronize_session=False)
    db.query(AdminLabAssignment).filter(AdminLabAssignment.admin_id == lab_account.admin_id).delete(synchronize_session=False)
    db.query(AdminAccount).filter(AdminAccount.admin_id.in_([super_account.admin_id, lab_account.admin_id])).delete(synchronize_session=False)
    db.query(Device).filter(
        Device.device_id.in_([dev1_id, dev2_id, legacy_dev_id, unknown_lab_dev_id])
    ).delete(synchronize_session=False)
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


def test_acknowledging_resolved_alert_returns_conflict_and_preserves_state(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    alert_id = env["alert1_id"]

    resolve_res = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers=headers)
    assert resolve_res.status_code == 200
    resolved_at = resolve_res.json()["resolved_at"]

    acknowledge_res = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)
    assert acknowledge_res.status_code == 409
    assert acknowledge_res.json()["detail"] == "Cannot transition alert from RESOLVED to ACKNOWLEDGED"

    alerts_res = client.get("/api/v1/alerts", headers=headers)
    alert = next(item for item in alerts_res.json()["alerts"] if item["alert_id"] == alert_id)
    assert alert["status"] == "RESOLVED"
    assert alert["resolved_at"] == resolved_at


def test_repeated_acknowledge_is_idempotent(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    alert_id = env["alert1_id"]

    first = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)
    second = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == "ACKNOWLEDGED"
    assert second.json()["acknowledged_at"] == first.json()["acknowledged_at"]
    assert second.json()["acknowledged_by"] == first.json()["acknowledged_by"]


def test_repeated_resolve_is_idempotent(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    alert_id = env["alert1_id"]

    first = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers=headers)
    second = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == "RESOLVED"
    assert second.json()["resolved_at"] == first.json()["resolved_at"]
    assert second.json()["resolved_by"] == first.json()["resolved_by"]


def test_lab_admin_cannot_acknowledge_other_lab_alert(env):
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    alert_id = env["alert2_id"]

    res = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)
    assert res.status_code == 403


@pytest.mark.parametrize(
    ("action", "expected_status"),
    [("acknowledge", "ACKNOWLEDGED"), ("resolve", "RESOLVED")],
)
def test_legacy_alert_transition_broadcasts_canonical_lab(env, monkeypatch, action, expected_status):
    broadcast_calls = []

    async def record_broadcast(event_data, lab_id=None):
        broadcast_calls.append((event_data, lab_id))

    monkeypatch.setattr(manager, "broadcast", record_broadcast)
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    response = client.post(
        f"/api/v1/alerts/{env['legacy_alert_id']}/{action}",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == expected_status
    assert response.json()["lab_id"] == env["lab1_id"]
    assert len(broadcast_calls) == 1
    event_data, broadcast_lab_id = broadcast_calls[0]
    assert event_data["type"] == "alert.updated"
    assert broadcast_lab_id == env["lab1_id"]
    assert event_data["lab_id"] == env["lab1_id"]
    assert event_data["data"]["lab_id"] == env["lab1_id"]
    assert event_data["data"]["status"] == expected_status


def test_legacy_alert_without_resolvable_device_lab_fails_closed(env, monkeypatch):
    broadcast_calls = []

    async def record_broadcast(event_data, lab_id=None):
        broadcast_calls.append((event_data, lab_id))

    monkeypatch.setattr(manager, "broadcast", record_broadcast)
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    response = client.post(
        f"/api/v1/alerts/{env['unresolved_legacy_alert_id']}/acknowledge",
        headers=headers,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Alert laboratory could not be resolved"
    assert broadcast_calls == []

    alerts_response = client.get("/api/v1/alerts", headers=headers)
    alert = next(
        item
        for item in alerts_response.json()["alerts"]
        if item["alert_id"] == env["unresolved_legacy_alert_id"]
    )
    assert alert["status"] == "OPEN"


def test_lab_admin_cannot_transition_legacy_alert_in_another_lab(env, monkeypatch):
    broadcast_calls = []

    async def record_broadcast(event_data, lab_id=None):
        broadcast_calls.append((event_data, lab_id))

    monkeypatch.setattr(manager, "broadcast", record_broadcast)
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    response = client.post(
        f"/api/v1/alerts/{env['cross_lab_legacy_alert_id']}/resolve",
        headers=headers,
    )

    assert response.status_code == 403
    assert broadcast_calls == []

    super_headers = {"Authorization": f"Bearer {env['super_token']}"}
    alerts_response = client.get("/api/v1/alerts", headers=super_headers)
    alert = next(
        item
        for item in alerts_response.json()["alerts"]
        if item["alert_id"] == env["cross_lab_legacy_alert_id"]
    )
    assert alert["status"] == "OPEN"


def test_legacy_device_alert_uses_canonical_lab_and_broadcast_scope(env, monkeypatch):
    broadcast_calls = []

    async def record_broadcast(event_data, lab_id=None):
        broadcast_calls.append((event_data, lab_id))

    monkeypatch.setattr(manager, "broadcast", record_broadcast)
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "device_id": env["legacy_dev_id"],
            "title": "Legacy device alert",
            "description": "Alert from a device with only a valid lab name.",
        },
    )

    assert res.status_code == 201, res.text
    assert res.json()["lab_id"] == env["lab1_id"]
    assert res.json()["lab_name"].startswith("Alert Lab 1")
    assert len(broadcast_calls) == 1
    event_data, broadcast_lab_id = broadcast_calls[0]
    assert broadcast_lab_id == env["lab1_id"]
    assert event_data["lab_id"] == env["lab1_id"]


def test_legacy_device_with_unknown_lab_is_rejected(env):
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "device_id": env["unknown_lab_dev_id"],
            "lab_id": env["lab1_id"],
            "title": "Unknown-lab device alert",
            "description": "A supplied lab must not substitute for an unresolved device laboratory.",
        },
    )

    assert res.status_code == 404
    assert res.json()["detail"] == "Device laboratory could not be resolved"


def test_alert_creation_rejects_device_and_lab_mismatch(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "device_id": env["dev1_id"],
            "lab_id": env["lab2_id"],
            "title": "Mismatched alert",
            "description": "The caller-supplied lab differs from the device's canonical lab.",
        },
    )

    assert res.status_code == 400
    assert res.json()["detail"] == "Alert laboratory does not match device laboratory"


def test_lab_admin_cannot_create_for_cross_lab_device_or_global_scope(env):
    headers = {"Authorization": f"Bearer {env['lab_token']}"}

    cross_lab_res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "device_id": env["dev2_id"],
            "title": "Cross-lab alert attempt",
            "description": "A lab admin cannot create an alert for another laboratory.",
        },
    )
    mismatched_lab_res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "device_id": env["dev1_id"],
            "lab_id": env["lab2_id"],
            "title": "Mismatched lab scope attempt",
            "description": "The caller-supplied lab must match the device's canonical lab.",
        },
    )
    global_res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "title": "Unscoped alert attempt",
            "description": "A lab admin cannot create an alert without a laboratory scope.",
        },
    )

    assert cross_lab_res.status_code == 403
    assert mismatched_lab_res.status_code == 400
    assert global_res.status_code == 403


def test_super_admin_can_create_global_alert_without_device(env):
    headers = {"Authorization": f"Bearer {env['super_token']}"}
    res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "title": f"System-wide alert {env['lab1_id'][-8:]}",
            "description": "Super-admin global alerts remain supported.",
        },
    )

    assert res.status_code == 201, res.text
    assert res.json()["lab_id"] is None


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


def test_get_alerts_resolves_legacy_alerts_and_excludes_foreign_legacy(env):
    lab_headers = {"Authorization": f"Bearer {env['lab_token']}"}
    res = client.get("/api/v1/alerts", headers=lab_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    by_id = {item["alert_id"]: item for item in data["alerts"]}

    assert env["alert1_id"] in by_id
    assert env["legacy_alert_id"] in by_id
    assert by_id[env["legacy_alert_id"]]["lab_id"] == env["lab1_id"]
    assert by_id[env["legacy_alert_id"]]["lab_name"].startswith("Alert Lab 1")
    assert env["alert2_id"] not in by_id
    assert env["cross_lab_legacy_alert_id"] not in by_id
    assert env["unresolved_legacy_alert_id"] not in by_id

    # Summary counts must include resolvable legacy alert in lab1 (HIGH + WARNING = 2)
    assert data["summary"]["warning_count"] == 2
    assert data["summary"]["unresolved_count"] == 2
    assert data["summary"]["total_count"] == 2


def test_alert_counts_medium_consistency_pagination_and_multi_severity(env):
    headers = {"Authorization": f"Bearer {env['lab_token']}"}
    created_med = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "device_id": env["dev1_id"],
            "title": "High Memory Pressure",
            "description": "RAM reached 92%",
            "severity": "MEDIUM",
            "category": "Resource Usage",
        },
    )
    assert created_med.status_code == 201, created_med.text
    med_id = created_med.json()["alert_id"]

    # Blank inputs must be rejected cleanly
    blank_res = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={"device_id": env["dev1_id"], "title": "   ", "description": "Valid"},
    )
    assert blank_res.status_code == 422

    # Summary must account for MEDIUM without dropping unresolved counts
    all_res = client.get("/api/v1/alerts", headers=headers)
    assert all_res.status_code == 200
    summary = all_res.json()["summary"]
    assert (
        summary["critical_count"] + summary["warning_count"] + summary["info_count"]
        == summary["unresolved_count"]
    )
    assert summary["warning_count"] == 3  # alert1 (HIGH) + legacy_alert (WARNING) + med (MEDIUM)

    # Multi-severity comma filter + pagination metadata
    paged_1 = client.get(
        "/api/v1/alerts?severity=WARNING,HIGH,MEDIUM&limit=2&offset=0",
        headers=headers,
    )
    paged_2 = client.get(
        "/api/v1/alerts?severity=WARNING,HIGH,MEDIUM&limit=2&offset=2",
        headers=headers,
    )
    assert paged_1.status_code == 200 and paged_2.status_code == 200
    assert paged_1.json()["filtered_count"] == 3
    assert len(paged_1.json()["alerts"]) == 2
    assert len(paged_2.json()["alerts"]) == 1
    page_ids = [a["alert_id"] for a in paged_1.json()["alerts"] + paged_2.json()["alerts"]]
    assert len(set(page_ids)) == 3
    assert med_id in page_ids

    # Resolve medium alert and verify summary decrements cleanly
    assert client.post(f"/api/v1/alerts/{med_id}/resolve", headers=headers).status_code == 200
    after_resolve = client.get("/api/v1/alerts", headers=headers).json()["summary"]
    assert after_resolve["warning_count"] == 2
    assert after_resolve["unresolved_count"] == 2


def test_live_websocket_alert_broadcasts_and_faculty_rbac(env):
    db = SessionLocal()
    faculty_id = None
    try:
        fac_account = auth_service.create_account(
            db, f"faculty_{uuid.uuid4().hex[:6]}", "FacultySecret123!", "FACULTY"
        )
        db.flush()
        faculty_id = fac_account.admin_id
        db.add(
            AdminLabAssignment(
                assignment_id=str(uuid.uuid4()),
                admin_id=fac_account.admin_id,
                lab_id=env["lab1_id"],
                active=True,
            )
        )
        _, fac_token = auth_service.create_session(db, fac_account, env["dev1_id"])
        db.commit()
    finally:
        db.close()

    try:
        fac_headers = {"Authorization": f"Bearer {fac_token}"}
        lab_headers = {"Authorization": f"Bearer {env['lab_token']}"}
        super_headers = {"Authorization": f"Bearer {env['super_token']}"}

        # FACULTY can read scoped alerts but cannot create/acknowledge/resolve
        assert client.get("/api/v1/alerts", headers=fac_headers).status_code == 200
        assert client.post(f"/api/v1/alerts/{env['alert1_id']}/acknowledge", headers=fac_headers).status_code == 403
        assert client.post(f"/api/v1/alerts/{env['alert1_id']}/resolve", headers=fac_headers).status_code == 403

        with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{env['lab_token']}"]) as ws_lab1:
            with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{fac_token}"]) as ws_fac1:
                # Create alert on lab2 -> lab1 WS subscribers must NOT receive it
                res_lab2 = client.post(
                    "/api/v1/alerts",
                    headers=super_headers,
                    json={
                        "device_id": env["dev2_id"],
                        "title": "Lab2 Isolated Event",
                        "description": "Should not reach lab1 sockets",
                        "severity": "CRITICAL",
                    },
                )
                assert res_lab2.status_code == 201
                ws_lab1.send_text("ping")
                assert ws_lab1.receive_text() == "pong"
                ws_fac1.send_text("ping")
                assert ws_fac1.receive_text() == "pong"

                # Create alert on legacy device in lab1 -> both lab1 ADMIN & FACULTY receive canonical alert.created
                res_leg = client.post(
                    "/api/v1/alerts",
                    headers=lab_headers,
                    json={
                        "device_id": env["legacy_dev_id"],
                        "title": "Legacy WS Event",
                        "description": "Triggered via legacy workstation",
                        "severity": "CRITICAL",
                    },
                )
                assert res_leg.status_code == 201
                created_id = res_leg.json()["alert_id"]

                msg_lab = ws_lab1.receive_json()
                msg_fac = ws_fac1.receive_json()
                assert msg_lab["type"] == "alert.created"
                assert msg_lab["lab_id"] == env["lab1_id"]
                assert msg_lab["data"]["alert_id"] == created_id
                assert msg_fac["type"] == "alert.created"
                assert msg_fac["data"]["alert_id"] == created_id

                # Acknowledge emits alert.updated; repeated acknowledge emits nothing duplicate
                assert client.post(f"/api/v1/alerts/{created_id}/acknowledge", headers=lab_headers).status_code == 200
                upd_lab = ws_lab1.receive_json()
                upd_fac = ws_fac1.receive_json()
                assert upd_lab["type"] == "alert.updated"
                assert upd_lab["data"]["status"] == "ACKNOWLEDGED"
                assert upd_fac["type"] == "alert.updated"
                assert upd_fac["data"]["status"] == "ACKNOWLEDGED"

                assert client.post(f"/api/v1/alerts/{created_id}/acknowledge", headers=lab_headers).status_code == 200
                ws_lab1.send_text("ping")
                assert ws_lab1.receive_text() == "pong"
    finally:
        if faculty_id:
            db = SessionLocal()
            try:
                db.query(AdminSession).filter(AdminSession.admin_id == faculty_id).delete(synchronize_session=False)
                db.query(AdminLabAssignment).filter(AdminLabAssignment.admin_id == faculty_id).delete(synchronize_session=False)
                db.query(AdminAccount).filter(AdminAccount.admin_id == faculty_id).delete(synchronize_session=False)
                db.commit()
            finally:
                db.close()
