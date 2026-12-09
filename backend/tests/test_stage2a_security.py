"""Stage 2A Security Regression Tests.

Covers every remediation item in Stage 2A on an isolated SQLite database:
1. Access-attempt integrity: PENDING requirement, device binding, expiration, replay prevention, terminal state cancel guards.
2. Lab assignment role validation (rejects STUDENT and SUPER_ADMIN).
3. Alert creation & retrieval isolation (foreign device bypass, unscoped lab_id=None rejection/exclusion, cross-lab filters).
4. Energy estimation POST endpoint auth + lab scoping.
5. STUDENT role rejection across administrative APIs.
6. Presence diagnostics without device_id (LAB_ADMIN, FACULTY, empty assignments, STUDENT).
7. Missing-lab schedule authorization (no FK crash) & timezone-naive override expiry.
8. CORS preflight support for PATCH.
9. Bounded pagination across list endpoints.
10. Failed-login Security Alert WebSocket broadcast & DB rollback resilience.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccessEvent,
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    Alert,
    DecisionEvent,
    Device,
    Lab,
    LabSchedule,
    ShutdownEvent,
    WorkstationOverride,
)
from backend.app.services.auth import AuthService


@pytest.fixture
def sec_env():
    """Creates isolated labs, devices, users (SUPER_ADMIN, LAB_ADMIN, LAB_ADMIN_EMPTY, FACULTY, STUDENT), and tokens."""
    suffix = uuid4().hex[:8]
    auth = AuthService()
    with SessionLocal() as db:
        lab_a_id = f"S2A-LAB-A-{suffix}"
        lab_b_id = f"S2A-LAB-B-{suffix}"
        dev_a_id = f"S2A-PC-A-{suffix}"
        dev_b_id = f"S2A-PC-B-{suffix}"

        lab_a = Lab(lab_id=lab_a_id, name=f"Stage2A Lab A {suffix}", active=True)
        lab_b = Lab(lab_id=lab_b_id, name=f"Stage2A Lab B {suffix}", active=True)
        db.add_all([lab_a, lab_b])

        dev_a = Device(
            device_id=dev_a_id,
            pc_number=f"PC-A-{suffix}",
            device_name="Workstation A",
            lab_name=lab_a.name,
            lab_id=lab_a_id,
            last_seen_at=datetime.now(timezone.utc),
        )
        dev_b = Device(
            device_id=dev_b_id,
            pc_number=f"PC-B-{suffix}",
            device_name="Workstation B",
            lab_name=lab_b.name,
            lab_id=lab_b_id,
            last_seen_at=datetime.now(timezone.utc),
        )
        db.add_all([dev_a, dev_b])

        super_acc = auth.create_account(db, f"s2a_super_{suffix}", "SuperSecretPass123!", "SUPER_ADMIN")
        lab_acc = auth.create_account(db, f"s2a_lab_{suffix}", "LabSecretPass123!", "LAB_ADMIN")
        lab_empty_acc = auth.create_account(db, f"s2a_lab_empty_{suffix}", "EmptyLabPass123!", "LAB_ADMIN")
        faculty_acc = auth.create_account(db, f"s2a_fac_{suffix}", "FacultySecretPass123!", "FACULTY")
        student_acc = auth.create_account(db, f"s2a_stud_{suffix}", "StudentSecretPass123!", "STUDENT")
        db.flush()

        # Assign lab_acc and faculty_acc strictly to lab_a
        db.add_all([
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=lab_acc.admin_id, lab_id=lab_a_id, active=True),
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=faculty_acc.admin_id, lab_id=lab_a_id, active=True),
        ])

        alert_a = Alert(
            alert_id=f"s2a-alt-a-{suffix}",
            device_id=dev_a_id,
            lab_id=lab_a_id,
            title="Alert Lab A",
            description="Scoped A",
            severity="WARNING",
            category="System",
            status="OPEN",
            source="System Monitor",
            created_at=datetime.now(timezone.utc),
        )
        alert_b = Alert(
            alert_id=f"s2a-alt-b-{suffix}",
            device_id=dev_b_id,
            lab_id=lab_b_id,
            title="Alert Lab B",
            description="Scoped B",
            severity="CRITICAL",
            category="Security",
            status="OPEN",
            source="System Monitor",
            created_at=datetime.now(timezone.utc),
        )
        alert_global = Alert(
            alert_id=f"s2a-alt-g-{suffix}",
            device_id=None,
            lab_id=None,
            title="Global Unscoped Alert",
            description="No lab assigned",
            severity="CRITICAL",
            category="Security",
            status="OPEN",
            source="System Monitor",
            created_at=datetime.now(timezone.utc),
        )
        db.add_all([alert_a, alert_b, alert_global])

        _, super_tok = auth.create_session(db, super_acc, dev_a_id)
        _, lab_tok = auth.create_session(db, lab_acc, dev_a_id)
        _, lab_empty_tok = auth.create_session(db, lab_empty_acc, dev_a_id)
        _, faculty_tok = auth.create_session(db, faculty_acc, dev_a_id)
        _, student_tok = auth.create_session(db, student_acc, dev_a_id)
        db.commit()

        device_tokens: dict[str, str] = {}
        with TestClient(app) as registration_client:
            for device_id, lab_id in ((dev_a_id, lab_a_id), (dev_b_id, lab_b_id)):
                registration = registration_client.post(
                    "/api/v1/devices/register",
                    json={
                        "device_id": device_id,
                        "pc_number": device_id,
                        "device_name": device_id,
                        "lab_name": lab_id,
                    },
                )
                assert registration.status_code == 200
                device_tokens[device_id] = registration.json()["device_token"]

        return {
            "client": TestClient(app),
            "suffix": suffix,
            "lab_a_id": lab_a_id,
            "lab_b_id": lab_b_id,
            "dev_a_id": dev_a_id,
            "dev_b_id": dev_b_id,
            "super_id": super_acc.admin_id,
            "super_user": super_acc.username,
            "lab_id": lab_acc.admin_id,
            "lab_user": lab_acc.username,
            "faculty_id": faculty_acc.admin_id,
            "student_id": student_acc.admin_id,
            "alert_a_id": alert_a.alert_id,
            "alert_b_id": alert_b.alert_id,
            "alert_global_id": alert_global.alert_id,
            "super_headers": {"Authorization": f"Bearer {super_tok}"},
            "lab_headers": {"Authorization": f"Bearer {lab_tok}"},
            "lab_empty_headers": {"Authorization": f"Bearer {lab_empty_tok}"},
            "faculty_headers": {"Authorization": f"Bearer {faculty_tok}"},
            "student_headers": {"Authorization": f"Bearer {student_tok}"},
            "dev_a_token": device_tokens[dev_a_id],
            "dev_b_token": device_tokens[dev_b_id],
        }


# ---------------------------------------------------------------------------
# 1 & 2. Access-Attempt Replay, Device Binding, Expiration & Cancel Guards
# ---------------------------------------------------------------------------

def test_login_requires_valid_pending_access_attempt_and_blocks_replay(sec_env):
    client = sec_env["client"]
    dev_a = sec_env["dev_a_id"]
    dev_b = sec_env["dev_b_id"]

    # 1. Login without registered access attempt rejected (400)
    res_missing = client.post("/api/v1/auth/admin/login", json={
        "event_id": str(uuid4()),
        "device_id": dev_a,
        "username": sec_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_missing.status_code == 400

    # 2. Device mismatch rejected WITHOUT mutating PENDING event
    event_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": dev_a}).status_code == 200
    res_mismatch = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": dev_b,
        "username": sec_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_mismatch.status_code == 400

    # Re-registering same event_id on different device fails (409)
    res_dup_dev = client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": dev_b})
    assert res_dup_dev.status_code == 409

    # 3. Valid login succeeds and returns admin_id; replay is blocked (409)
    res_ok = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": dev_a,
        "username": sec_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_ok.status_code == 200
    assert res_ok.json()["admin_id"] == sec_env["super_id"]

    # Wrong password on AUTHORIZED event must NOT reset status to FAILED
    res_replay_bad = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": dev_a,
        "username": sec_env["super_user"],
        "password": "WrongPassword999!",
    })
    assert res_replay_bad.status_code == 409
    with SessionLocal() as db:
        assert db.get(AdminAccessEvent, event_id).status == "AUTHORIZED"

    # Valid password replay blocked (409)
    res_replay_good = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": dev_a,
        "username": sec_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_replay_good.status_code == 409

    # Cancelling an already AUTHORIZED event blocked (409)
    dev_a_headers = {"X-Device-Token": sec_env["dev_a_token"]}
    assert client.post(f"/api/v1/admin/access-attempt/{event_id}/cancel", headers=dev_a_headers).status_code == 409
    # Re-registering AUTHORIZED event_id blocked (409)
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": dev_a}).status_code == 409


def test_cancelled_failed_and_expired_access_attempts_cannot_authenticate(sec_env):
    client = sec_env["client"]
    dev_a = sec_env["dev_a_id"]
    dev_b = sec_env["dev_b_id"]
    dev_a_headers = {"X-Device-Token": sec_env["dev_a_token"]}

    # Device mismatch on cancel blocked (400) without mutating PENDING event
    cancel_dev_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": cancel_dev_id, "device_id": dev_a}).status_code == 200
    assert client.post(f"/api/v1/admin/access-attempt/{cancel_dev_id}/cancel?device_id={dev_b}", headers=dev_a_headers).status_code == 400
    with SessionLocal() as db:
        assert db.get(AdminAccessEvent, cancel_dev_id).status == "PENDING"
    assert client.post(f"/api/v1/admin/access-attempt/{cancel_dev_id}/cancel?device_id={dev_a}", headers=dev_a_headers).status_code == 200

    # 1. Cancelled attempt cannot login and cannot be cancelled twice
    cancelled_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": cancelled_id, "device_id": dev_a}).status_code == 200
    assert client.post(f"/api/v1/admin/access-attempt/{cancelled_id}/cancel", headers=dev_a_headers).status_code == 200
    assert client.post(f"/api/v1/admin/access-attempt/{cancelled_id}/cancel", headers=dev_a_headers).status_code == 409
    res_cancelled_login = client.post("/api/v1/auth/admin/login", json={
        "event_id": cancelled_id,
        "device_id": dev_a,
        "username": sec_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_cancelled_login.status_code == 409

    # 2. Failed attempt transitions to FAILED and cannot be replayed with valid credentials
    failed_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": failed_id, "device_id": dev_a}).status_code == 200
    assert client.post("/api/v1/auth/admin/login", json={
        "event_id": failed_id,
        "device_id": dev_a,
        "username": sec_env["lab_user"],
        "password": "WrongPassword999!",
    }).status_code == 401
    # Failed login then cleared on another valid login, while replaying failed_id fails with 409
    assert client.post("/api/v1/auth/admin/login", json={
        "event_id": failed_id,
        "device_id": dev_a,
        "username": sec_env["lab_user"],
        "password": "LabSecretPass123!",
    }).status_code == 409
    assert client.post(f"/api/v1/admin/access-attempt/{failed_id}/cancel", headers=dev_a_headers).status_code == 409

    # 3. Expired PENDING attempt fails (400), becomes EXPIRED, and cannot be cancelled (409)
    expired_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": expired_id, "device_id": dev_a}).status_code == 200
    with SessionLocal() as db:
        ev = db.get(AdminAccessEvent, expired_id)
        ev.attempted_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        db.commit()
    res_expired = client.post("/api/v1/auth/admin/login", json={
        "event_id": expired_id,
        "device_id": dev_a,
        "username": sec_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_expired.status_code == 400
    with SessionLocal() as db:
        assert db.get(AdminAccessEvent, expired_id).status == "EXPIRED"
    assert client.post(f"/api/v1/admin/access-attempt/{expired_id}/cancel", headers=dev_a_headers).status_code == 409


# ---------------------------------------------------------------------------
# 3. Lab Assignment Role Validation
# ---------------------------------------------------------------------------

def test_lab_assignment_rejects_student_and_super_admin_and_allows_faculty(sec_env):
    client = sec_env["client"]
    super_headers = sec_env["super_headers"]
    lab_b = sec_env["lab_b_id"]

    # Reject STUDENT
    res_student = client.post(f"/api/v1/admin/{sec_env['student_id']}/labs/{lab_b}", headers=super_headers)
    assert res_student.status_code == 400

    # Reject SUPER_ADMIN
    res_super = client.post(f"/api/v1/admin/{sec_env['super_id']}/labs/{lab_b}", headers=super_headers)
    assert res_super.status_code == 400

    # Non-SUPER_ADMIN rejected (403)
    res_non_super = client.post(f"/api/v1/admin/{sec_env['faculty_id']}/labs/{lab_b}", headers=sec_env["lab_headers"])
    assert res_non_super.status_code == 403

    # Allow FACULTY assignment cleanly
    res_faculty = client.post(f"/api/v1/admin/{sec_env['faculty_id']}/labs/{lab_b}", headers=super_headers)
    assert res_faculty.status_code == 200
    assert client.delete(f"/api/v1/admin/{sec_env['faculty_id']}/labs/{lab_b}", headers=super_headers).status_code == 200


# ---------------------------------------------------------------------------
# 4. Alert Lab Isolation & Creation Bypasses
# ---------------------------------------------------------------------------

def test_alert_creation_and_retrieval_lab_isolation(sec_env):
    client = sec_env["client"]
    lab_headers = sec_env["lab_headers"]
    super_headers = sec_env["super_headers"]

    # 1. Bypass vector fixed: LAB_ADMIN omits lab_id and targets foreign device_id -> 403
    res_foreign_dev = client.post("/api/v1/alerts", headers=lab_headers, json={
        "device_id": sec_env["dev_b_id"],
        "title": "Injected Cross-Lab Alert",
        "description": "Should be denied",
    })
    assert res_foreign_dev.status_code == 403

    # 2. Mismatched lab_id (assigned) + device_id (foreign) -> 400
    res_mismatch = client.post("/api/v1/alerts", headers=lab_headers, json={
        "lab_id": sec_env["lab_a_id"],
        "device_id": sec_env["dev_b_id"],
        "title": "Mismatched Alert",
        "description": "Should be denied",
    })
    assert res_mismatch.status_code == 400

    # 3. Unscoped global alert by LAB_ADMIN (neither lab_id nor device_id) -> 403
    res_unscoped = client.post("/api/v1/alerts", headers=lab_headers, json={
        "title": "Global Alert",
        "description": "Unscoped",
    })
    assert res_unscoped.status_code == 403

    # 4. Assigned lab alert by LAB_ADMIN succeeds (with implicit lab_id via assigned device_id)
    res_valid = client.post("/api/v1/alerts", headers=lab_headers, json={
        "device_id": sec_env["dev_a_id"],
        "title": "Valid Lab A Alert",
        "description": "Allowed",
    })
    assert res_valid.status_code == 201
    assert res_valid.json()["lab_id"] == sec_env["lab_a_id"]

    # 5. LAB_ADMIN GET /alerts excludes foreign AND unscoped (lab_id=None) alerts
    res_list = client.get("/api/v1/alerts", headers=lab_headers)
    assert res_list.status_code == 200
    ids = {a["alert_id"] for a in res_list.json()["alerts"]}
    assert sec_env["alert_a_id"] in ids
    assert sec_env["alert_b_id"] not in ids
    assert sec_env["alert_global_id"] not in ids

    # Explicit assigned lab_id creation succeeds for LAB_ADMIN
    res_explicit_ok = client.post("/api/v1/alerts", headers=lab_headers, json={
        "lab_id": sec_env["lab_a_id"],
        "title": "Explicit Lab A Alert",
        "description": "Explicit lab_id within assigned scope",
    })
    assert res_explicit_ok.status_code == 201

    # Filtering to assigned lab name succeeds; foreign lab_id or device_id returns 403 for LAB_ADMIN
    lab_a_name = f"Stage2A Lab A {sec_env['suffix']}"
    lab_b_name = f"Stage2A Lab B {sec_env['suffix']}"
    assert client.get(f"/api/v1/alerts?lab_id={lab_a_name}", headers=lab_headers).status_code == 200
    assert client.get(f"/api/v1/alerts?lab_id={sec_env['lab_b_id']}", headers=lab_headers).status_code == 403
    assert client.get(f"/api/v1/alerts?lab_id={lab_b_name}", headers=lab_headers).status_code == 403
    assert client.get(f"/api/v1/alerts?device_id={sec_env['dev_b_id']}", headers=lab_headers).status_code == 403

    # LAB_ADMIN with zero assignments gets empty alert list safely (and does NOT see global alert)
    res_empty = client.get("/api/v1/alerts", headers=sec_env["lab_empty_headers"])
    assert res_empty.status_code == 200
    assert res_empty.json()["alerts"] == []
    assert res_empty.json()["summary"]["total_count"] == 0

    # FACULTY can read assigned lab alerts, denied foreign lab alerts, denied creating alerts
    res_fac = client.get("/api/v1/alerts", headers=sec_env["faculty_headers"])
    assert res_fac.status_code == 200
    fac_ids = {a["alert_id"] for a in res_fac.json()["alerts"]}
    assert sec_env["alert_a_id"] in fac_ids
    assert sec_env["alert_b_id"] not in fac_ids
    assert sec_env["alert_global_id"] not in fac_ids
    assert client.post("/api/v1/alerts", headers=sec_env["faculty_headers"], json={
        "lab_id": sec_env["lab_a_id"], "title": "Fac", "description": "Denied"
    }).status_code == 403

    # SUPER_ADMIN sees both labs and unscoped alerts
    res_super = client.get("/api/v1/alerts", headers=super_headers)
    assert res_super.status_code == 200
    super_ids = {a["alert_id"] for a in res_super.json()["alerts"]}
    assert {sec_env["alert_a_id"], sec_env["alert_b_id"], sec_env["alert_global_id"]}.issubset(super_ids)


# ---------------------------------------------------------------------------
# 5 & 6. Energy Estimation Auth/Scoping & STUDENT Denials Across Admin APIs
# ---------------------------------------------------------------------------

def test_energy_estimation_authorization_and_lab_isolation(sec_env):
    client = sec_env["client"]
    payload_a = {"device_id": sec_env["dev_a_id"], "duration_seconds": 3600.0, "power_watts": 100.0}
    payload_b = {"device_id": sec_env["dev_b_id"], "duration_seconds": 3600.0, "power_watts": 100.0}
    dev_a_headers = {"X-Device-Token": sec_env["dev_a_token"]}
    dev_b_headers = {"X-Device-Token": sec_env["dev_b_token"]}

    for path in ("/api/v1/analytics/energy/estimate", "/api/v1/energy/estimate"):
        # Unauthenticated -> 401
        assert client.post(path, json={
            "device_id": "S2A-NO-TOKEN",
            "duration_seconds": 3600.0,
            "power_watts": 100.0,
        }).status_code == 401
        # Device auth is independent of Admin role.
        assert client.post(path, json=payload_a, headers=dev_a_headers).status_code == 200
        assert client.post(path, json=payload_b, headers=dev_b_headers).status_code == 200
        # A valid token cannot claim another device.
        assert client.post(path, json=payload_b, headers=dev_a_headers).status_code == 403


def test_student_denied_across_administrative_endpoints(sec_env):
    client = sec_env["client"]
    sh = sec_env["student_headers"]
    lab_a = sec_env["lab_a_id"]
    dev_a = sec_env["dev_a_id"]

    get_endpoints = [
        "/api/v1/labs",
        "/api/v1/alerts",
        "/api/v1/policies",
        "/api/v1/diagnostics/presence",
        f"/api/v1/diagnostics/presence?device_id={dev_a}",
        "/api/v1/analytics/energy",
        "/api/v1/devices",
        f"/api/v1/devices/{dev_a}",
        f"/api/v1/devices/{dev_a}/state",
        f"/api/v1/devices/{dev_a}/decisions",
        f"/api/v1/devices/{dev_a}/overrides",
        f"/api/v1/devices/{dev_a}/web-activity",
        f"/api/v1/devices/{dev_a}/file-activity",
        f"/api/v1/devices/{dev_a}/applications",
        f"/api/v1/devices/{dev_a}/shutdown-status",
        f"/api/v1/devices/{dev_a}/shutdown-events",
        f"/api/v1/labs/{lab_a}/schedules",
        "/api/v1/dashboard/stats",
        "/api/v1/audit-logs",
        "/api/v1/assistant/status",
    ]
    for url in get_endpoints:
        res = client.get(url, headers=sh)
        assert res.status_code == 403, f"Expected 403 for STUDENT on {url}, got {res.status_code}: {res.text}"


# ---------------------------------------------------------------------------
# 7, 8, 9, 10. Diagnostics Without device_id, Schedules/Overrides, CORS, Pagination
# ---------------------------------------------------------------------------

def test_presence_diagnostics_without_device_id_roles_and_empty_scope(sec_env):
    client = sec_env["client"]

    # LAB_ADMIN with assigned lab gets its workstation cleanly (previously AttributeError)
    res_lab = client.get("/api/v1/diagnostics/presence", headers=sec_env["lab_headers"])
    assert res_lab.status_code == 200
    assert res_lab.json()["lab_id"] == sec_env["lab_a_id"]

    # FACULTY with assigned lab gets its workstation cleanly
    res_fac = client.get("/api/v1/diagnostics/presence", headers=sec_env["faculty_headers"])
    assert res_fac.status_code == 200
    assert res_fac.json()["lab_id"] == sec_env["lab_a_id"]

    # LAB_ADMIN with zero assignments gets 403 (never falls back to foreign lab)
    res_empty = client.get("/api/v1/diagnostics/presence", headers=sec_env["lab_empty_headers"])
    assert res_empty.status_code == 403


def test_missing_lab_schedules_404_and_naive_override_expiry(sec_env):
    client = sec_env["client"]

    # LAB_ADMIN requesting nonexistent lab returns 404 without FK crash
    res_missing = client.get(f"/api/v1/labs/NONEXISTENT-{sec_env['suffix']}/schedules", headers=sec_env["lab_headers"])
    assert res_missing.status_code == 404

    # Expired naive/UTC override expires cleanly during GET /overrides
    with SessionLocal() as db:
        sess = db.query(AdminSession).filter_by(status="ACTIVE").first()
        ov_id = str(uuid4())
        db.add(WorkstationOverride(
            override_id=ov_id,
            device_id=sec_env["dev_a_id"],
            admin_session_id=sess.admin_session_id,
            reason="Past expiry naive test",
            started_at=datetime.now(timezone.utc) - timedelta(hours=2),
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            status="ACTIVE",
        ))
        db.commit()

    res_ov = client.get(f"/api/v1/devices/{sec_env['dev_a_id']}/overrides", headers=sec_env["lab_headers"])
    assert res_ov.status_code == 200
    matched = [item for item in res_ov.json() if item["override_id"] == ov_id]
    assert len(matched) == 1
    assert matched[0]["status"] == "EXPIRED"


def test_cors_allows_patch_and_pagination_bounds(sec_env):
    client = sec_env["client"]

    # CORS preflight PATCH support for maintenance endpoints
    preflight = client.options(
        "/api/v1/maintenance/fake-id",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert preflight.status_code == 200
    allowed_methods = preflight.headers.get("access-control-allow-methods", "")
    assert "PATCH" in allowed_methods

    # Bounded pagination validation (limit > 500 or <= 0 rejected with 422)
    paginated_paths = [
        "/api/v1/labs",
        "/api/v1/devices",
        "/api/v1/policies",
        f"/api/v1/labs/{sec_env['lab_a_id']}/schedules",
        f"/api/v1/devices/{sec_env['dev_a_id']}/overrides",
        f"/api/v1/devices/{sec_env['dev_a_id']}/decisions",
        f"/api/v1/devices/{sec_env['dev_a_id']}/web-activity",
        f"/api/v1/devices/{sec_env['dev_a_id']}/file-activity",
        f"/api/v1/devices/{sec_env['dev_a_id']}/applications",
        f"/api/v1/devices/{sec_env['dev_a_id']}/shutdown-events",
        f"/api/v1/devices/{sec_env['dev_a_id']}/maintenance",
    ]
    for path in paginated_paths:
        assert client.get(f"{path}?limit=501", headers=sec_env["super_headers"]).status_code == 422
        assert client.get(f"{path}?limit=0", headers=sec_env["super_headers"]).status_code == 422

    # Pagination slicing works on schedules
    for idx in range(3):
        client.post(f"/api/v1/labs/{sec_env['lab_a_id']}/schedules", headers=sec_env["super_headers"], json={
            "lab_id": sec_env["lab_a_id"],
            "schedule_name": f"Sched {idx}",
            "start_time": "09:00:00",
            "end_time": "10:00:00",
        })
    page1 = client.get(f"/api/v1/labs/{sec_env['lab_a_id']}/schedules?limit=2&offset=0", headers=sec_env["super_headers"])
    page2 = client.get(f"/api/v1/labs/{sec_env['lab_a_id']}/schedules?limit=2&offset=2", headers=sec_env["super_headers"])
    assert page1.status_code == 200 and len(page1.json()) == 2
    assert page2.status_code == 200 and len(page2.json()) == 1


# ---------------------------------------------------------------------------
# 11. Failed-Login WebSocket Security Alert Broadcast & Rollback Resilience
# ---------------------------------------------------------------------------

def test_failed_login_broadcasts_security_alert_over_websocket(sec_env):
    client = sec_env["client"]
    token = sec_env["lab_headers"]["Authorization"].split(" ", 1)[1]
    event_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": sec_env["dev_a_id"]}).status_code == 200

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        res_fail = client.post("/api/v1/auth/admin/login", json={
            "event_id": event_id,
            "device_id": sec_env["dev_a_id"],
            "username": sec_env["lab_user"],
            "password": "WrongPassword999!",
        })
        assert res_fail.status_code == 401
        msg = ws.receive_json()
        assert msg["type"] == "alert.created"
        assert msg["lab_id"] == sec_env["lab_a_id"]
        assert msg["data"]["category"] == "Security"
        assert msg["data"]["severity"] == "CRITICAL"


def test_failed_login_handles_alert_db_failure_with_clean_rollback(sec_env):
    client = sec_env["client"]
    event_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": sec_env["dev_a_id"]}).status_code == 200

    # Simulate unexpected failure inside AlertResponse construction / commit path during failed login
    with patch("backend.app.schemas.alerts.AlertResponse", side_effect=RuntimeError("Simulated alert failure")):
        res = client.post("/api/v1/auth/admin/login", json={
            "event_id": event_id,
            "device_id": sec_env["dev_a_id"],
            "username": sec_env["lab_user"],
            "password": "WrongPassword999!",
        })
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid administrator credentials"
    with SessionLocal() as db:
        assert db.get(AdminAccessEvent, event_id).status == "FAILED"
