from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminLabAssignment,
    AuthorizationAuditEvent,
    FileActivity,
    Lab,
    WebActivity,
)
from backend.app.services.auth import AuthService
from backend.app.services.security_retention import delete_expired_activity_events


def _setup_monitoring_env(monkeypatch):
    suffix = uuid4().hex[:8]
    lab_a = f"MON-LAB-A-{suffix}"
    lab_b = f"MON-LAB-B-{suffix}"
    pc_a = f"MON-PC-A-{suffix}"
    pc_b = f"MON-PC-B-{suffix}"
    agent_token = "m" * 40
    browser_token = "b" * 40
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({pc_a: agent_token, pc_b: agent_token}))
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", json.dumps({pc_a: browser_token, pc_b: browser_token}))

    client = TestClient(app)
    auth = AuthService()
    with SessionLocal.begin() as db:
        db.add(Lab(lab_id=lab_a, name=f"Monitoring Lab A {suffix}", active=True))
        db.add(Lab(lab_id=lab_b, name=f"Monitoring Lab B {suffix}", active=True))

    for pc, lab_id in ((pc_a, lab_a), (pc_b, lab_b)):
        res = client.post(
            "/api/v1/devices/register",
            headers={"X-SmartLab-Agent-Token": agent_token},
            json={"device_id": pc, "pc_number": pc[-4:], "device_name": pc, "lab_name": lab_id},
        )
        assert res.status_code == 200, res.text

    sess_res = client.post(
        "/api/v1/device-sessions",
        headers={"X-SmartLab-Agent-Token": agent_token},
        json={
            "event_id": str(uuid4()),
            "session_id": str(uuid4()),
            "device_id": pc_a,
            "mode": "USER / STUDENT MODE",
        },
    )
    assert sess_res.status_code in (200, 201, 202), sess_res.text
    session_a = sess_res.json()["session_id"]

    tokens: dict[str, str] = {}
    with SessionLocal.begin() as db:
        for key, role in (
            ("SUPER_ADMIN", "SUPER_ADMIN"),
            ("LAB_ADMIN", "LAB_ADMIN"),
            ("LAB_ASSISTANT", "LAB_ASSISTANT"),
            ("SUBJECT_TEACHER", "SUBJECT_TEACHER"),
            ("FACULTY", "FACULTY"),
            ("STUDENT", "STUDENT"),
            ("OTHER_FACULTY", "FACULTY"),
        ):
            acc = auth.create_account(db, f"mon_{key.lower()}_{suffix}", "MonitorPass123!", role)
            if key in {"LAB_ADMIN", "LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY"}:
                db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=acc.admin_id, lab_id=lab_a, active=True))
            elif key == "OTHER_FACULTY":
                db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=acc.admin_id, lab_id=lab_b, active=True))
            tokens[key] = auth.create_session(db, acc, pc_a)[1]

    headers = {k: {"Authorization": f"Bearer {tok}"} for k, tok in tokens.items()}
    return {
        "client": client,
        "lab_a": lab_a,
        "lab_b": lab_b,
        "pc_a": pc_a,
        "pc_b": pc_b,
        "session_a": session_a,
        "headers": headers,
        "agent_headers": {"X-SmartLab-Agent-Token": agent_token},
        "browser_headers": {"X-SmartLab-Browser-Token": browser_token},
    }


def test_web_activity_monotonic_reconciliation_sanitization_and_analytics(monkeypatch):
    env = _setup_monitoring_env(monkeypatch)
    client = env["client"]
    pc_a = env["pc_a"]
    sess_a = env["session_a"]
    super_h = env["headers"]["SUPER_ADMIN"]
    agent_h = env["agent_headers"]

    # Configure lab policy with restricted domain & excluded domain for privacy
    pol_res = client.post(
        "/api/v1/policies",
        headers=super_h,
        json={
            "lab_id": env["lab_a"],
            "policy_name": f"PrivacyPolicy-{pc_a}",
            "effective_from": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            "idle_threshold_seconds": 300,
            "restricted_domains": ["youtube.com"],
            "privacy_excluded_domains": ["accounts.google.com"],
            "capture_full_url": True,
            "enforce_restrictions": True,
        },
    )
    assert pol_res.status_code == 200, pol_res.text

    now_ts = datetime.now(timezone.utc).timestamp()
    visit_acad = f"visit-acad-{uuid4().hex[:8]}"

    # 1. Initial visit event with sensitive query token that must be stripped
    r1 = client.post(
        "/api/v1/web-activity",
        headers=agent_h,
        json={
            "event_id": str(uuid4()),
            "visit_id": visit_acad,
            "device_id": pc_a,
            "device_session_id": sess_a,
            "browser": "Chrome",
            "full_url": "https://docs.python.org/3/library/pathlib.html?access_token=secret&section=intro",
            "page_title": "pathlib - Object-oriented paths",
            "event_type": "PAGE_VISIT",
            "status": "ACTIVE",
            "visit_started_at": now_ts - 60,
            "last_activity_at": now_ts - 30,
            "active_duration_seconds": 30.0,
            "inactive_duration_seconds": 0.0,
            "idle_duration_seconds": 0.0,
            "total_duration_seconds": 30.0,
            "subject_username": "student_alice",
            "timestamp": now_ts - 30,
            "collector": "browser_extension",
        },
    )
    assert r1.status_code == 202

    # 2. Finalize same visit_id after background tab switch + idle + browser close
    final_ev_id = str(uuid4())
    r2 = client.post(
        "/api/v1/web-activity",
        headers=agent_h,
        json={
            "event_id": final_ev_id,
            "visit_id": visit_acad,
            "device_id": pc_a,
            "device_session_id": sess_a,
            "browser": "Chrome",
            "full_url": "https://docs.python.org/3/library/pathlib.html?section=intro",
            "page_title": "pathlib - Python Docs",
            "event_type": "TAB_CLOSED",
            "status": "COMPLETED",
            "visit_started_at": now_ts - 60,
            "last_activity_at": now_ts - 10,
            "ended_at": now_ts - 5,
            "active_duration_seconds": 40.0,
            "inactive_duration_seconds": 10.0,
            "idle_duration_seconds": 5.0,
            "total_duration_seconds": 55.0,
            "subject_username": "student_alice",
            "timestamp": now_ts - 5,
            "collector": "browser_extension",
        },
    )
    assert r2.status_code == 202

    # 3. Stale out-of-order ACTIVE heartbeat must NOT double-count or regress status/durations
    r_stale = client.post(
        "/api/v1/web-activity",
        headers=agent_h,
        json={
            "event_id": str(uuid4()),
            "visit_id": visit_acad,
            "device_id": pc_a,
            "device_session_id": sess_a,
            "browser": "Chrome",
            "full_url": "https://docs.python.org/3/library/pathlib.html",
            "event_type": "HEARTBEAT",
            "status": "ACTIVE",
            "visit_started_at": now_ts - 60,
            "active_duration_seconds": 12.0,
            "timestamp": now_ts - 45,
            "collector": "browser_extension",
        },
    )
    assert r_stale.status_code == 202

    # 4. Exact event_id replay returns already_accepted
    r_dup = client.post(
        "/api/v1/web-activity",
        headers=agent_h,
        json={
            "event_id": final_ev_id,
            "visit_id": visit_acad,
            "device_id": pc_a,
            "device_session_id": sess_a,
            "browser": "Chrome",
            "timestamp": now_ts - 5,
        },
    )
    assert r_dup.status_code == 202
    assert r_dup.json() == {"status": "already_accepted"}

    # 5. Restricted domain + privacy excluded domain via browser-visits/events endpoint
    r_restr = client.post(
        "/api/v1/browser-visits/events",
        headers=env["browser_headers"],
        json={
            "event_id": str(uuid4()),
            "visit_id": f"visit-yt-{uuid4().hex[:8]}",
            "device_id": pc_a,
            "browser": "Edge",
            "full_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "page_title": "Video Stream",
            "status": "BLOCKED",
            "active_duration_seconds": 12.0,
            "total_duration_seconds": 12.0,
            "timestamp": now_ts - 2,
        },
    )
    assert r_restr.status_code == 202

    r_priv = client.post(
        "/api/v1/browser-visits/events",
        headers=env["browser_headers"],
        json={
            "event_id": str(uuid4()),
            "visit_id": f"visit-priv-{uuid4().hex[:8]}",
            "device_id": pc_a,
            "browser": "Chrome",
            "full_url": "https://accounts.google.com/signin/v2/sl/pwd",
            "page_title": "Confidential Login",
            "status": "COMPLETED",
            "active_duration_seconds": 8.0,
            "total_duration_seconds": 8.0,
            "timestamp": now_ts - 1,
        },
    )
    assert r_priv.status_code == 202

    # Check browser policy disclosure endpoint includes new privacy fields
    pol_ext = client.get(
        f"/api/v1/browser-visits/policy?device_id={pc_a}",
        headers=env["browser_headers"],
    )
    assert pol_ext.status_code == 200
    assert "accounts.google.com" in pol_ext.json()["privacy_excluded_domains"]

    # Query /api/v1/monitoring/web-activity and verify deduplication, sanitization & classification
    listed = client.get(f"/api/v1/monitoring/web-activity?device_id={pc_a}", headers=super_h)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 3
    by_domain = {item["domain"]: item for item in body["items"]}
    docs = by_domain["docs.python.org"]
    assert docs["active_duration_seconds"] == 40.0
    assert docs["inactive_duration_seconds"] == 10.0
    assert docs["idle_duration_seconds"] == 5.0
    assert docs["status"] == "COMPLETED"
    assert docs["classification"] == "ACADEMIC"
    assert "access_token" not in (docs["full_url"] or "")
    assert "section=intro" in (docs["url_path"] or "")
    assert docs["subject_username"] == "student_alice"

    priv = by_domain["accounts.google.com"]
    assert priv["full_url"] is None
    assert priv["url_path"] is None
    assert priv["page_title"] is None

    yt = by_domain["www.youtube.com"]
    assert yt["classification"] == "RESTRICTED"
    assert yt["status"] == "BLOCKED"

    # Analytics endpoint verifies accurate breakdown & excludes synthetic process noise
    analytics = client.get(f"/api/v1/monitoring/analytics?device_id={pc_a}", headers=super_h)
    assert analytics.status_code == 200
    an = analytics.json()
    assert an["total_visits"] == 3
    assert an["academic_seconds"] == 40.0
    assert an["restricted_seconds"] == 12.0
    assert an["total_browsing_seconds"] == 60.0
    assert an["idle_seconds"] == 5.0
    assert an["top_websites_by_active_duration"][0]["domain"] == "docs.python.org"
    assert len(an["daily_trends"]) >= 1
    assert an["policy_disclosure"]["screenshots_disabled"] is True
    assert an["policy_disclosure"]["keylogging_disabled"] is True


def test_file_activity_rbac_redaction_and_audit_logging(monkeypatch):
    env = _setup_monitoring_env(monkeypatch)
    client = env["client"]
    pc_a = env["pc_a"]
    sess_a = env["session_a"]
    headers = env["headers"]
    now_ts = datetime.now(timezone.utc).timestamp()

    rename_res = client.post(
        "/api/v1/file-activity",
        headers=env["agent_headers"],
        json={
            "event_id": str(uuid4()),
            "device_id": pc_a,
            "device_session_id": sess_a,
            "timestamp": now_ts,
            "operation": "FILE_RENAME",
            "file_name": "final_report.pdf",
            "file_extension": ".pdf",
            "directory": r"C:\Users\secret_student_99\Documents\Lab3",
            "previous_file_name": "draft.pdf",
            "previous_directory": r"C:\Users\secret_student_99\Downloads",
            "process_name": "explorer.exe",
            "subject_username": "secret_student_99",
            "source_mechanism": "watchdog_rdcw",
        },
    )
    assert rename_res.status_code == 202

    # LAB_ADMIN sees full path and username
    admin_res = client.get(f"/api/v1/monitoring/file-activity?device_id={pc_a}", headers=headers["LAB_ADMIN"])
    assert admin_res.status_code == 200
    admin_item = admin_res.json()["items"][0]
    assert admin_item["previous_file_name"] == "draft.pdf"
    assert admin_item["subject_username"] == "secret_student_99"
    assert "secret_student_99" in admin_item["directory"]

    # FACULTY gets username redacted AND Windows user profile path segment redacted
    fac_res = client.get(f"/api/v1/monitoring/file-activity?device_id={pc_a}", headers=headers["FACULTY"])
    assert fac_res.status_code == 200
    fac_item = fac_res.json()["items"][0]
    assert fac_item["subject_username"] is None
    assert "secret_student_99" not in fac_item["directory"]
    assert "[redacted]" in fac_item["directory"]
    assert "secret_student_99" not in (fac_item["previous_directory"] or "")

    # FACULTY searching by hidden student username cannot enumerate or infer matches
    probe_res = client.get(
        f"/api/v1/monitoring/file-activity?device_id={pc_a}&q=secret_student_99",
        headers=headers["FACULTY"],
    )
    assert probe_res.status_code == 200
    assert probe_res.json()["items"] == []

    # Cross-lab FACULTY receives 403; STUDENT receives 403
    assert client.get(f"/api/v1/monitoring/file-activity?device_id={pc_a}", headers=headers["OTHER_FACULTY"]).status_code == 403
    assert client.get("/api/v1/monitoring/file-activity", headers=headers["STUDENT"]).status_code == 403

    # Verify administrator audit access recorded
    with SessionLocal() as db:
        audit_rows = (
            db.query(AuthorizationAuditEvent)
            .filter_by(resource_type="FILE_ACTIVITY", resource_id=pc_a, result="ALLOWED")
            .all()
        )
        assert len(audit_rows) >= 1


def test_monitoring_retention_removes_only_expired_rows(monkeypatch):
    env = _setup_monitoring_env(monkeypatch)
    now = datetime.now(timezone.utc)
    old_id = str(uuid4())
    fresh_id = str(uuid4())
    old_file_id = str(uuid4())
    fresh_file_id = str(uuid4())

    with SessionLocal.begin() as db:
        db.add_all([
            WebActivity(
                event_id=old_id,
                device_id=env["pc_a"],
                device_session_id=env["session_a"],
                browser="Chrome",
                domain="old.example.edu",
                timestamp=now - timedelta(days=45),
            ),
            WebActivity(
                event_id=fresh_id,
                device_id=env["pc_a"],
                device_session_id=env["session_a"],
                browser="Chrome",
                domain="fresh.example.edu",
                timestamp=now - timedelta(days=2),
            ),
            FileActivity(
                event_id=old_file_id,
                device_id=env["pc_a"],
                device_session_id=env["session_a"],
                timestamp=now - timedelta(days=45),
                operation="FILE_CREATE",
                file_name="old.txt",
                file_extension=".txt",
                directory="C:\\Work",
            ),
            FileActivity(
                event_id=fresh_file_id,
                device_id=env["pc_a"],
                device_session_id=env["session_a"],
                timestamp=now - timedelta(days=2),
                operation="FILE_CREATE",
                file_name="fresh.txt",
                file_extension=".txt",
                directory="C:\\Work",
            ),
        ])

    with SessionLocal() as db:
        deleted = delete_expired_activity_events(db, now=now, web_retention_days=30, file_retention_days=30)
        assert deleted >= 2
        assert db.query(WebActivity).filter_by(event_id=old_id).first() is None
        assert db.query(WebActivity).filter_by(event_id=fresh_id).first() is not None
        assert db.query(FileActivity).filter_by(event_id=old_file_id).first() is None
        assert db.query(FileActivity).filter_by(event_id=fresh_file_id).first() is not None
