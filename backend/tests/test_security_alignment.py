import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    ActivityAttribution,
    AdminLabAssignment,
    BrowserVisit,
    Device,
    Lab,
    LabSchedule,
    LabScheduleContext,
    SecurityEvent,
    WorkstationSecurityEvent,
)
from backend.app.services.auth import AuthService
from backend.app.services.device_auth import issue_token_for_device
from backend.app.services.security_retention import delete_expired_security_events

client = TestClient(app)
auth_service = AuthService()


def _setup_alignment_env(monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"ALIGN-LAB-{suffix}"
    device_id = f"ALIGN-PC-{suffix}"
    browser_token = "C" * 40
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", json.dumps({device_id: browser_token}))

    with SessionLocal() as db:
        lab = Lab(lab_id=lab_id, name=f"Align Lab {suffix}")
        db.add(lab)
        db.flush()
        device = Device(
            device_id=device_id,
            pc_number="01",
            device_name="Align PC 01",
            lab_id=lab_id,
            lab_name=lab.name,
        )
        db.add(device)
        db.flush()
        device_token, _ = issue_token_for_device(device)

        admin = auth_service.create_account(
            db, f"align_admin_{suffix}", "StrongPass-123!", "LAB_ADMIN"
        )
        teacher = auth_service.create_account(
            db, f"align_teacher_{suffix}", "StrongPass-123!", "SUBJECT_TEACHER"
        )
        db.flush()
        for acc in (admin, teacher):
            db.add(
                AdminLabAssignment(
                    assignment_id=str(uuid.uuid4()),
                    admin_id=acc.admin_id,
                    lab_id=lab_id,
                    active=True,
                )
            )
        _, admin_session = auth_service.create_session(db, admin, "WEB_DASHBOARD")
        _, teacher_session = auth_service.create_session(db, teacher, "WEB_DASHBOARD")

        now = datetime.now(timezone.utc)
        sched_id = str(uuid.uuid4())
        start_t = (now - timedelta(minutes=30)).astimezone().time().replace(microsecond=0)
        end_t = (now + timedelta(minutes=30)).astimezone().time().replace(microsecond=0)
        if start_t > end_t:
            start_t = datetime.strptime("00:00:00", "%H:%M:%S").time()
            end_t = datetime.strptime("23:59:59", "%H:%M:%S").time()

        db.add(
            LabSchedule(
                schedule_id=sched_id,
                lab_id=lab_id,
                schedule_name="Unified Practical",
                schedule_date=now.astimezone().date(),
                start_time=start_t,
                end_time=end_t,
                enabled=True,
            )
        )
        db.flush()
        db.add(
            LabScheduleContext(
                schedule_id=sched_id,
                subject_name="Systems Security",
                subject_ref="CS-410",
                batch_name="Batch X",
                batch_ref="BX",
                teacher_admin_id=teacher.admin_id,
                workstation_ids=[device_id],
                created_by=admin.admin_id,
            )
        )
        db.commit()
    return {
        "lab_id": lab_id,
        "device_id": device_id,
        "schedule_id": sched_id,
        "teacher_id": teacher.admin_id,
        "admin_headers": {"Authorization": f"Bearer {admin_session}"},
        "teacher_headers": {"Authorization": f"Bearer {teacher_session}"},
        "device_headers": {"X-Device-Token": device_token},
        "browser_headers": {"X-SmartLab-Browser-Token": browser_token},
    }


def test_bidirectional_restricted_app_sync_and_attribution(monkeypatch):
    env = _setup_alignment_env(monkeypatch)
    now = datetime.now(timezone.utc)

    # 1) Create policy in MonitoringPolicy -> visible in /security/restricted-applications/effective & accepted by /security/events
    mon_pol = client.post(
        "/api/v1/policies",
        headers=env["admin_headers"],
        json={
            "lab_id": env["lab_id"],
            "policy_name": "Dual Sync Policy",
            "effective_from": (now - timedelta(minutes=5)).isoformat(),
            "idle_threshold_seconds": 600,
            "warning_duration_seconds": 60,
            "restricted_applications": ["discord.exe"],
            "restricted_domains": ["example.com"],
            "enforce_restrictions": True,
        },
    )
    assert mon_pol.status_code == 200, mon_pol.text

    # 2) Create policy in /security/restricted-applications -> visible in /agent/{id}/control & accepted by /agent/{id}/security-events
    ra_pol = client.post(
        "/api/v1/security/restricted-applications",
        headers=env["admin_headers"],
        json={
            "lab_id": env["lab_id"],
            "process_name": "vlc.exe",
            "display_name": "VLC Media Player",
            "category": "Media",
            "enabled": True,
        },
    )
    assert ra_pol.status_code == 201, ra_pol.text

    control = client.get(
        f"/api/v1/agent/{env['device_id']}/control",
        headers=env["device_headers"],
    )
    assert control.status_code == 200, control.text
    ctl_json = control.json()
    assert set(ctl_json["restrictions"]["applications"]) >= {"discord.exe", "vlc.exe"}
    assert "discord.exe" in ctl_json["policy"]["restricted_applications"]

    effective = client.get(
        "/api/v1/security/restricted-applications/effective",
        headers=env["device_headers"],
    )
    assert effective.status_code == 200, effective.text
    effective_map = {item["process_name"]: item["policy_id"] for item in effective.json()["items"]}
    assert "discord.exe" in effective_map and "vlc.exe" in effective_map

    # Post APP_VIOLATION referencing MonitoringPolicy-synced policy_id
    sec_event = client.post(
        "/api/v1/security/events",
        headers=env["device_headers"],
        json={
            "event_id": str(uuid.uuid4()),
            "event_type": "APP_VIOLATION",
            "severity": "WARNING",
            "subject_username": "student_alpha",
            "details": {"process_name": "discord.exe", "policy_id": effective_map["discord.exe"]},
            "occurred_at": now.isoformat(),
        },
    )
    assert sec_event.status_code == 202, sec_event.text

    # Post RESTRICTED_APPLICATION for RestrictedApplication-synced process & RESTRICTED_WEBSITE via browser-visits
    ws_event_id = str(uuid.uuid4())
    agent_ev = client.post(
        f"/api/v1/agent/{env['device_id']}/security-events",
        headers=env["device_headers"],
        json={
            "event_id": ws_event_id,
            "kind": "RESTRICTED_APPLICATION",
            "process_name": "vlc.exe",
            "windows_user": "student_alpha",
            "action_taken": "TERMINATED",
            "recorded_at": now.isoformat(),
        },
    )
    assert agent_ev.status_code == 202, agent_ev.text

    # Idempotent retry does not duplicate attribution
    agent_ev_retry = client.post(
        f"/api/v1/agent/{env['device_id']}/security-events",
        headers=env["device_headers"],
        json={
            "event_id": ws_event_id,
            "kind": "RESTRICTED_APPLICATION",
            "process_name": "vlc.exe",
            "windows_user": "student_alpha",
            "action_taken": "TERMINATED",
            "recorded_at": now.isoformat(),
        },
    )
    assert agent_ev_retry.status_code == 202
    assert agent_ev_retry.json()["status"] == "already_accepted"

    web_ev = client.post(
        "/api/v1/browser-visits/violations",
        headers=env["browser_headers"],
        json={
            "event_id": str(uuid.uuid4()),
            "device_id": env["device_id"],
            "domain": "sub.example.com",
            "blocked": True,
        },
    )
    assert web_ev.status_code == 202, web_ev.text

    # Subject Teacher sees all 3 events attributed to their schedule in /activity/reports, with usernames redacted
    report = client.get(
        "/api/v1/activity/reports",
        headers=env["teacher_headers"],
        params={"schedule_id": env["schedule_id"]},
    )
    assert report.status_code == 200, report.text
    items = report.json()["items"]
    types = {row["event_type"] for row in items}
    assert {"APP_VIOLATION", "RESTRICTED_APPLICATION", "RESTRICTED_WEBSITE"} <= types
    assert all(row["subject_username"] is None for row in items)
    assert all(row["teacher_admin_id"] == env["teacher_id"] for row in items)


def test_unified_retention_cleans_workstation_security_events_and_browser_visits(monkeypatch):
    env = _setup_alignment_env(monkeypatch)
    now = datetime.now(timezone.utc)
    old_ts = now - timedelta(days=45)
    fresh_ts = now - timedelta(days=3)

    with SessionLocal() as db:
        old_wse = str(uuid.uuid4())
        new_wse = str(uuid.uuid4())
        db.add_all([
            WorkstationSecurityEvent(
                event_id=old_wse,
                device_id=env["device_id"],
                kind="CONCURRENT_LOGON",
                detail="Old logon",
                recorded_at=old_ts,
                severity="HIGH",
            ),
            WorkstationSecurityEvent(
                event_id=new_wse,
                device_id=env["device_id"],
                kind="CONCURRENT_LOGON",
                detail="Recent logon",
                recorded_at=fresh_ts,
                severity="HIGH",
            ),
            ActivityAttribution(
                source_type="WORKSTATION_SECURITY_EVENT",
                source_event_id=old_wse,
                event_type="CONCURRENT_LOGON",
                device_id=env["device_id"],
                lab_id=env["lab_id"],
                attribution_status="UNSCHEDULED_LAB_ACTIVITY",
                details={},
                occurred_at=old_ts,
                received_at=old_ts,
            ),
            ActivityAttribution(
                source_type="WORKSTATION_SECURITY_EVENT",
                source_event_id=new_wse,
                event_type="CONCURRENT_LOGON",
                device_id=env["device_id"],
                lab_id=env["lab_id"],
                attribution_status="UNSCHEDULED_LAB_ACTIVITY",
                details={},
                occurred_at=fresh_ts,
                received_at=fresh_ts,
            ),
            BrowserVisit(
                device_id=env["device_id"],
                lab_id=env["lab_id"],
                schedule_id=env["schedule_id"],
                schedule_name="Unified Practical",
                url="https://old.example.org/",
                recorded_at=old_ts,
            ),
            BrowserVisit(
                device_id=env["device_id"],
                lab_id=env["lab_id"],
                schedule_id=env["schedule_id"],
                schedule_name="Unified Practical",
                url="https://fresh.example.org/",
                recorded_at=fresh_ts,
            ),
        ])
        db.commit()

        deleted = delete_expired_security_events(db, now=now, retention_days=30)
        assert deleted >= 2
        assert db.get(WorkstationSecurityEvent, old_wse) is None
        assert db.get(WorkstationSecurityEvent, new_wse) is not None
        assert (
            db.query(ActivityAttribution)
            .filter_by(source_type="WORKSTATION_SECURITY_EVENT", source_event_id=old_wse)
            .count()
            == 0
        )
        assert (
            db.query(ActivityAttribution)
            .filter_by(source_type="WORKSTATION_SECURITY_EVENT", source_event_id=new_wse)
            .count()
            == 1
        )
        assert (
            db.query(BrowserVisit)
            .filter_by(device_id=env["device_id"])
            .count()
            == 1
        )
