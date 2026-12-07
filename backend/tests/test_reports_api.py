from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminLabAssignment,
    Alert,
    AuthorizationAuditEvent,
    Device,
    DeviceSession,
    FileActivity,
    Lab,
    PCTelemetry,
    ShutdownEvent,
    WebActivity,
    WorkstationOverride,
    WorkstationStateHistory,
)
from backend.app.services.auth import AuthService


@pytest.fixture
def reports_env():
    suffix = uuid4().hex[:8]
    auth = AuthService()
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        lab_a_id = f"RPT-LAB-A-{suffix}"
        lab_b_id = f"RPT-LAB-B-{suffix}"
        dev_a1_id = f"RPT-PC-A1-{suffix}"
        dev_a2_id = f"RPT-PC-A2-{suffix}"
        dev_legacy_id = f"RPT-PC-LEG-{suffix}"
        dev_b1_id = f"RPT-PC-B1-{suffix}"

        lab_a = Lab(lab_id=lab_a_id, name=f"Reports Lab A {suffix}", active=True)
        lab_b = Lab(lab_id=lab_b_id, name=f"Reports Lab B {suffix}", active=True)
        db.add_all([lab_a, lab_b])

        # A1: Online, fresh telemetry & activity, active session, completed shutdown
        dev_a1 = Device(
            device_id=dev_a1_id,
            pc_number=f"PC-A1-{suffix[:4]}",
            device_name="Alpha Workstation",
            lab_name=lab_a.name,
            lab_id=lab_a_id,
            last_seen_at=now - timedelta(seconds=5),
        )
        # A2: Online heartbeat, stale telemetry (400s old), stale activity (400s old)
        dev_a2 = Device(
            device_id=dev_a2_id,
            pc_number=f"PC-A2-{suffix[:4]}",
            device_name="Stale Sensor Workstation",
            lab_name=lab_a.name,
            lab_id=lab_a_id,
            last_seen_at=now - timedelta(seconds=8),
        )
        # Legacy device with lab_id=None (resolved via lab_name)
        dev_legacy = Device(
            device_id=dev_legacy_id,
            pc_number=f"PC-LEG-{suffix[:4]}",
            device_name="Legacy Workstation",
            lab_name=lab_a.name,
            lab_id=None,
            last_seen_at=now - timedelta(minutes=15),
        )
        # B1: Lab B workstation (isolated from Lab A admins/faculty)
        dev_b1 = Device(
            device_id=dev_b1_id,
            pc_number=f"PC-B1-{suffix[:4]}",
            device_name="Beta Isolated Workstation",
            lab_name=lab_b.name,
            lab_id=lab_b_id,
            last_seen_at=now - timedelta(seconds=5),
        )
        db.add_all([dev_a1, dev_a2, dev_legacy, dev_b1])
        db.flush()

        # Telemetry: fresh on A1, stale on A2
        db.add_all([
            PCTelemetry(
                event_id=f"tel-a1-{suffix}",
                device_id=dev_a1_id,
                collected_at=now - timedelta(seconds=10),
                cpu_percent=42.5,
                memory_percent=58.0,
                disk_percent=30.0,
                bytes_sent=1024,
                bytes_received=2048,
                uptime_seconds=3600.0,
            ),
            PCTelemetry(
                event_id=f"tel-a2-stale-{suffix}",
                device_id=dev_a2_id,
                collected_at=now - timedelta(seconds=400),
                cpu_percent=91.0,
                memory_percent=88.0,
                disk_percent=75.0,
                bytes_sent=512,
                bytes_received=512,
                uptime_seconds=7200.0,
            ),
            PCTelemetry(
                event_id=f"tel-b1-{suffix}",
                device_id=dev_b1_id,
                collected_at=now - timedelta(seconds=10),
                cpu_percent=15.0,
                memory_percent=30.0,
                disk_percent=20.0,
                bytes_sent=100,
                bytes_received=200,
                uptime_seconds=1800.0,
            ),
        ])

        # Activity: fresh active on A1, stale on A2
        db.add_all([
            WorkstationStateHistory(
                event_id=f"act-a1-{suffix}",
                device_id=dev_a1_id,
                recorded_at=now - timedelta(seconds=10),
                idle_seconds=12.0,
                is_fresh=True,
            ),
            WorkstationStateHistory(
                event_id=f"act-a2-stale-{suffix}",
                device_id=dev_a2_id,
                recorded_at=now - timedelta(seconds=400),
                idle_seconds=2400.0,
                is_fresh=True,
            ),
        ])

        # Session & shutdowns for duration & energy reporting
        sess_a1_id = str(uuid4())
        db.add(
            DeviceSession(
                session_id=sess_a1_id,
                device_id=dev_a1_id,
                mode="USER",
                started_at=now - timedelta(hours=2),
                ended_at=now - timedelta(hours=1),
                duration_seconds=3600.0,
                status="stopped",
            )
        )
        # Real completed shutdown (2h ago -> 1h ago => ~1h off interval before telemetry)
        db.add_all([
            ShutdownEvent(
                event_id=f"shut-ok-{suffix}",
                device_id=dev_a1_id,
                candidate_at=now - timedelta(hours=3, minutes=2),
                executed_at=now - timedelta(hours=3),
                completed_at=now - timedelta(hours=3) + timedelta(seconds=10),
                status="COMPLETED",
                reason="Unused idle shutdown",
                created_at=now - timedelta(hours=3),
            ),
            ShutdownEvent(
                event_id=f"shut-sim-{suffix}",
                device_id=dev_a1_id,
                candidate_at=now - timedelta(hours=2),
                executed_at=now - timedelta(hours=2),
                completed_at=now - timedelta(hours=2),
                status="SIMULATED",
                reason="MOCK_TEST shutdown",
                created_at=now - timedelta(hours=2),
            ),
        ])

        # Private monitoring rows that must NEVER leak into reports
        db.add(
            WebActivity(
                event_id=f"web-priv-{suffix}",
                device_id=dev_a1_id,
                device_session_id=sess_a1_id,
                browser="chrome",
                domain="intranet.example.edu",
                url_path="/secret-exam-token-xyz",
                timestamp=now - timedelta(hours=1, minutes=30),
            )
        )
        db.add(
            FileActivity(
                event_id=f"file-priv-{suffix}",
                device_id=dev_a1_id,
                device_session_id=sess_a1_id,
                operation="WRITE",
                file_name="private_grades_secret.xlsx",
                file_extension=".xlsx",
                directory="C:/Users/SecretStudent/Documents",
                process_name="excel.exe",
                timestamp=now - timedelta(hours=1, minutes=25),
            )
        )

        # Alerts: Lab A recent + resolved, legacy Lab A (lab_id=None), old (> 20 days), and Lab B isolated
        db.add_all([
            Alert(
                alert_id=f"alt-a1-{suffix}",
                device_id=dev_a1_id,
                lab_id=lab_a_id,
                title="High CPU Spike Lab A",
                description="Spike on A1",
                severity="CRITICAL",
                category="Resource Usage",
                status="OPEN",
                source="Resource Monitor",
                created_at=now - timedelta(minutes=20),
            ),
            Alert(
                alert_id=f"alt-a-leg-{suffix}",
                device_id=dev_legacy_id,
                lab_id=None,
                title="=HYPERLINK(\"http://evil\",\"Legacy Lab A Formula Alert\")",
                description="Legacy alert resolved through device lab_name",
                severity="WARNING",
                category="System",
                status="RESOLVED",
                source="Legacy Monitor",
                created_at=now - timedelta(minutes=40),
                resolved_at=now - timedelta(minutes=10),
                resolved_by="super",
            ),
            Alert(
                alert_id=f"alt-a-old-{suffix}",
                device_id=dev_a1_id,
                lab_id=lab_a_id,
                title="Historical Month-Old Alert",
                description="Should be excluded from today/week ranges",
                severity="INFO",
                category="Schedule",
                status="RESOLVED",
                source="Scheduler",
                created_at=now - timedelta(days=20),
                resolved_at=now - timedelta(days=19, hours=23),
            ),
            Alert(
                alert_id=f"alt-b1-{suffix}",
                device_id=dev_b1_id,
                lab_id=lab_b_id,
                title="Isolated Lab B Secret Alert",
                description="Must not appear for Lab A admin",
                severity="CRITICAL",
                category="Security",
                status="OPEN",
                source="Security Agent",
                created_at=now - timedelta(minutes=15),
            ),
        ])

        super_acc = auth.create_account(db, f"rpt_super_{suffix}", "SuperSecretPass123!", "SUPER_ADMIN")
        lab_acc = auth.create_account(db, f"rpt_lab_{suffix}", "LabSecretPass123!", "LAB_ADMIN")
        lab_empty_acc = auth.create_account(db, f"rpt_empty_{suffix}", "EmptyLabPass123!", "LAB_ADMIN")
        fac_acc = auth.create_account(db, f"rpt_fac_{suffix}", "FacultySecretPass123!", "FACULTY")
        stu_acc = auth.create_account(db, f"rpt_stu_{suffix}", "StudentSecretPass123!", "STUDENT")
        db.flush()

        db.add_all([
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=lab_acc.admin_id, lab_id=lab_a_id, active=True),
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=fac_acc.admin_id, lab_id=lab_a_id, active=True),
        ])

        # Override & Audit events
        _, super_tok = auth.create_session(db, super_acc, dev_a1_id)
        _, lab_tok = auth.create_session(db, lab_acc, dev_a1_id)
        _, lab_empty_tok = auth.create_session(db, lab_empty_acc, dev_a1_id)
        _, fac_tok = auth.create_session(db, fac_acc, dev_a1_id)
        _, stu_tok = auth.create_session(db, stu_acc, dev_a1_id)
        db.flush()

        db.add(
            WorkstationOverride(
                override_id=str(uuid4()),
                device_id=dev_a1_id,
                admin_session_id=str(uuid4()),
                reason="Exam session",
                started_at=now - timedelta(minutes=10),
                expires_at=now + timedelta(hours=1),
                status="ACTIVE",
            )
        )
        db.add_all([
            AuthorizationAuditEvent(
                event_id=f"aud-a1-{suffix}",
                admin_id=lab_acc.admin_id,
                resource_type="OVERRIDE_CREATE",
                resource_id=f"{dev_a1_id}:ov1",
                resource_lab_id=lab_a_id,
                result="ALLOWED",
                recorded_at=now - timedelta(minutes=15),
            ),
            AuthorizationAuditEvent(
                event_id=f"aud-b1-{suffix}",
                admin_id=super_acc.admin_id,
                resource_type="POLICY",
                resource_id="pol-lab-b",
                resource_lab_id=lab_b_id,
                result="DENIED",
                recorded_at=now - timedelta(minutes=12),
            ),
        ])
        db.commit()

        return {
            "client": TestClient(app),
            "suffix": suffix,
            "lab_a_id": lab_a_id,
            "lab_b_id": lab_b_id,
            "dev_a1_id": dev_a1_id,
            "dev_a2_id": dev_a2_id,
            "dev_legacy_id": dev_legacy_id,
            "dev_b1_id": dev_b1_id,
            "super_headers": {"Authorization": f"Bearer {super_tok}"},
            "lab_headers": {"Authorization": f"Bearer {lab_tok}"},
            "lab_empty_headers": {"Authorization": f"Bearer {lab_empty_tok}"},
            "faculty_headers": {"Authorization": f"Bearer {fac_tok}"},
            "student_headers": {"Authorization": f"Bearer {stu_tok}"},
        }


def test_reports_authorization_scoping_and_privacy(reports_env):
    client = reports_env["client"]
    lab_a = reports_env["lab_a_id"]
    lab_b = reports_env["lab_b_id"]
    dev_a1 = reports_env["dev_a1_id"]
    dev_a2 = reports_env["dev_a2_id"]
    dev_b1 = reports_env["dev_b1_id"]

    # Unauthenticated rejected (401)
    assert client.get("/api/v1/analytics/reports").status_code == 401
    assert client.get("/api/v1/analytics/reports/export?format=csv").status_code == 401

    # STUDENT rejected (403) across JSON and exports
    assert client.get("/api/v1/analytics/reports", headers=reports_env["student_headers"]).status_code == 403
    assert client.get(
        "/api/v1/analytics/reports/export?format=pdf",
        headers=reports_env["student_headers"],
    ).status_code == 403

    # FACULTY gets scoped operational data, cannot access ADMINISTRATIVE_AUDIT or foreign lab/device
    res_fac = client.get(
        "/api/v1/analytics/reports?category=WORKSTATION_ACTIVITY&time_range=today",
        headers=reports_env["faculty_headers"],
    )
    assert res_fac.status_code == 200
    fac_body = res_fac.json()
    assert fac_body["audit_access"]["authorized"] is False
    assert fac_body["audit_rows"] == []
    assert fac_body["summary"]["audit_events_total"] is None
    fac_device_ids = {r["device_id"] for r in fac_body["workstation_rows"]}
    assert {dev_a1, dev_a2}.issubset(fac_device_ids)
    assert dev_b1 not in fac_device_ids

    assert (
        client.get(
            "/api/v1/analytics/reports?category=ADMINISTRATIVE_AUDIT",
            headers=reports_env["faculty_headers"],
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/analytics/reports?lab_id={lab_b}",
            headers=reports_env["faculty_headers"],
        ).status_code
        == 403
    )

    # LAB_ADMIN scoped strictly to Lab A (receives Lab A + legacy Lab A alerts, never Lab B)
    res_lab_alerts = client.get(
        "/api/v1/analytics/reports?category=ALERTS_INCIDENTS&time_range=today",
        headers=reports_env["lab_headers"],
    )
    assert res_lab_alerts.status_code == 200
    alert_titles = {a["title"] for a in res_lab_alerts.json()["alert_rows"]}
    assert "High CPU Spike Lab A" in alert_titles
    assert '=HYPERLINK("http://evil","Legacy Lab A Formula Alert")' in alert_titles
    assert "Historical Month-Old Alert" not in alert_titles
    assert "Isolated Lab B Secret Alert" not in alert_titles

    # Foreign device / cross-lab mismatch validation
    assert (
        client.get(
            f"/api/v1/analytics/reports?device_id={dev_b1}",
            headers=reports_env["lab_headers"],
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/analytics/reports?lab_id={lab_a}&device_id={dev_b1}",
            headers=reports_env["super_headers"],
        ).status_code
        == 400
    )

    # Unassigned LAB_ADMIN sees zero rows rather than leaking other labs
    res_empty = client.get(
        "/api/v1/analytics/reports?category=WORKSTATION_ACTIVITY",
        headers=reports_env["lab_empty_headers"],
    )
    assert res_empty.status_code == 200
    assert res_empty.json()["workstation_rows"] == []
    assert res_empty.json()["coverage"]["coverage_status"] == "NO_DATA"
    assert res_empty.json()["summary"]["average_utilization_percent"] is None

    # SUPER_ADMIN audit report works and never exposes private URLs/filenames
    res_audit = client.get(
        f"/api/v1/analytics/reports?category=ADMINISTRATIVE_AUDIT&lab_id={lab_a}&time_range=today",
        headers=reports_env["super_headers"],
    )
    assert res_audit.status_code == 200
    raw_text = res_audit.text
    assert "/secret-exam-token-xyz" not in raw_text
    assert "private_grades_secret.xlsx" not in raw_text
    audit_events = {r["event_id"] for r in res_audit.json()["audit_rows"]}
    assert f"aud-a1-{reports_env['suffix']}" in audit_events
    assert f"aud-b1-{reports_env['suffix']}" not in audit_events


def test_reports_stale_and_empty_handling_no_fabrication(reports_env):
    client = reports_env["client"]
    dev_a2 = reports_env["dev_a2_id"]

    # Stale telemetry (>120s) on dev_a2 must yield None for CPU/RAM/disk/idle (never return 91.0% stale CPU)
    res_stale = client.get(
        f"/api/v1/analytics/reports?category=WORKSTATION_ACTIVITY&device_id={dev_a2}&time_range=today",
        headers=reports_env["lab_headers"],
    )
    assert res_stale.status_code == 200
    body = res_stale.json()
    assert len(body["workstation_rows"]) == 1
    row = body["workstation_rows"][0]
    assert row["telemetry_fresh"] is False
    assert row["activity_fresh"] is False
    assert row["cpu_percent"] is None
    assert row["memory_percent"] is None
    assert row["disk_percent"] is None
    assert row["idle_seconds"] is None
    assert row["data_status"] == "STALE"
    # Even with historical duration evidence inside today's window, stale sensor must keep live metrics None.
    assert body["coverage"]["coverage_status"] == "STALE"
    assert any("stale" in note.lower() for note in body["coverage"]["data_notes"])

    # Workstation with zero period evidence returns utilization_percent=None and NO_DATA coverage
    res_no_ev = client.get(
        f"/api/v1/analytics/reports?category=WORKSTATION_ACTIVITY&device_id={reports_env['dev_legacy_id']}&time_range=today",
        headers=reports_env["lab_headers"],
    )
    assert res_no_ev.status_code == 200
    no_ev_body = res_no_ev.json()
    assert no_ev_body["workstation_rows"][0]["utilization_percent"] is None
    assert no_ev_body["summary"]["average_utilization_percent"] is None
    assert no_ev_body["coverage"]["coverage_status"] == "NO_DATA"

    # Invalid dates and future end_time rejected with 400
    assert (
        client.get(
            "/api/v1/analytics/reports?time_range=custom",
            headers=reports_env["lab_headers"],
        ).status_code
        == 400
    )
    future_end = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    assert (
        client.get(
            "/api/v1/analytics/reports",
            params={"end_time": future_end},
            headers=reports_env["lab_headers"],
        ).status_code
        == 400
    )


def test_reports_energy_filtering_and_exports_match_displayed_values(reports_env):
    client = reports_env["client"]
    lab_a = reports_env["lab_a_id"]
    dev_a1 = reports_env["dev_a1_id"]

    # 1. Fetch Energy JSON report and verify non-metered estimation & simulated exclusion
    energy_res = client.get(
        f"/api/v1/analytics/reports?category=ENERGY_USAGE&lab_id={lab_a}&device_id={dev_a1}&time_range=today",
        headers=reports_env["lab_headers"],
    )
    assert energy_res.status_code == 200
    energy_body = energy_res.json()
    assert energy_body["summary"]["is_energy_estimated"] is True
    assert energy_body["summary"]["is_energy_measured"] is False
    assert energy_body["summary"]["physically_verified_power_off"] is False
    assert len(energy_body["energy_rows"]) == 1
    assert energy_body["energy_rows"][0]["simulated_events_count"] == 1
    assert energy_body["energy_rows"][0]["shutdown_commands_dispatched_count"] == 1

    # 2. Fetch Alerts CSV & PDF and verify exact match + formula sanitization
    alerts_json = client.get(
        f"/api/v1/analytics/reports?category=ALERTS_INCIDENTS&lab_id={lab_a}&time_range=today",
        headers=reports_env["lab_headers"],
    ).json()
    assert alerts_json["summary"]["total_alerts"] == 2

    alerts_csv = client.get(
        f"/api/v1/analytics/reports/export?format=csv&category=ALERTS_INCIDENTS&lab_id={lab_a}&time_range=today",
        headers=reports_env["lab_headers"],
    )
    assert alerts_csv.status_code == 200
    assert "text/csv" in alerts_csv.headers["content-type"]
    csv_text = alerts_csv.text
    assert '"report_category","ALERTS_INCIDENTS"' in csv_text
    assert f'"lab_id","{lab_a}"' in csv_text
    assert '"total_alerts","2","count"' in csv_text
    assert "High CPU Spike Lab A" in csv_text
    # Leading '=' neutralized against Excel/CSV formula injection
    assert '"\'=HYPERLINK(""http://evil"",""Legacy Lab A Formula Alert"")"' in csv_text

    alerts_pdf = client.get(
        f"/api/v1/analytics/reports/export?format=pdf&category=ALERTS_INCIDENTS&lab_id={lab_a}&time_range=today",
        headers=reports_env["lab_headers"],
    )
    assert alerts_pdf.status_code == 200
    assert "application/pdf" in alerts_pdf.headers["content-type"]
    pdf_bytes = alerts_pdf.content
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert pdf_bytes.rstrip().endswith(b"%%EOF")
    assert b"xref" in pdf_bytes
    assert b"SmartLab Guardian - ALERTS INCIDENTS Report" in pdf_bytes
    assert b"High CPU Spike Lab A" in pdf_bytes

    # Unsupported format returns 400
    assert (
        client.get(
            "/api/v1/analytics/reports/export?format=xlsx",
            headers=reports_env["lab_headers"],
        ).status_code
        == 400
    )
