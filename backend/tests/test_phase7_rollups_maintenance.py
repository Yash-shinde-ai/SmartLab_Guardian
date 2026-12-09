from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.core.maintenance import roll_up
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    Device,
    DeviceSession,
    Lab,
    PCTelemetry,
    ShutdownEvent,
    WorkstationHourlyUsage,
    WorkstationStateHistory,
)
from backend.app.services.energy_analytics import EnergyAnalyticsService
from backend.app.services.reporting import ReportingService


def _create_session(db, username_prefix: str, role: str, lab_ids: list[str]) -> tuple[AdminSession, str]:
    account = AdminAccount(
        admin_id=str(uuid4()),
        username=f"{username_prefix}-{uuid4().hex[:6]}",
        password_hash="scrypt$dummy",
        role=role,
        enabled=True,
    )
    db.add(account)
    db.flush()
    for lab_id in lab_ids:
        db.add(
            AdminLabAssignment(
                assignment_id=str(uuid4()),
                admin_id=account.admin_id,
                lab_id=lab_id,
                active=True,
            )
        )
    raw_token = secrets.token_hex(32)
    session = AdminSession(
        admin_session_id=str(uuid4()),
        admin_id=account.admin_id,
        device_id="TEST-CONSOLE",
        role=role,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        started_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        status="ACTIVE",
    )
    db.add(session)
    db.commit()
    return session, raw_token


def test_energy_and_reporting_preserve_metrics_after_hourly_rollup(monkeypatch):
    monkeypatch.setenv("SMARTLAB_RAW_RETENTION_DAYS", "14")
    lab_id = f"ROLL-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-ROLL-{uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    old_hour = now - timedelta(days=20)

    with SessionLocal() as db:
        lab = Lab(lab_id=lab_id, name=f"Rollup Lab {lab_id}")
        db.add(lab)
        db.add(
            Device(
                device_id=dev_id,
                pc_number="R-01",
                device_name="Rollup PC 1",
                lab_id=lab_id,
                lab_name=lab.name,
                last_seen_at=now,
            )
        )
        db.commit()
        session, _ = _create_session(db, "rollup-admin", "SUPER_ADMIN", [lab_id])

        # Seed old raw telemetry & activity (>14d old) eligible for rollup
        db.add(
            PCTelemetry(
                event_id=str(uuid4()),
                device_id=dev_id,
                collected_at=old_hour + timedelta(minutes=5),
                cpu_percent=25.0,
                memory_percent=45.0,
                disk_percent=20.0,
                bytes_sent=0,
                bytes_received=0,
                uptime_seconds=100,
            )
        )
        db.add(
            PCTelemetry(
                event_id=str(uuid4()),
                device_id=dev_id,
                collected_at=old_hour + timedelta(minutes=25),
                cpu_percent=55.0,
                memory_percent=55.0,
                disk_percent=20.0,
                bytes_sent=0,
                bytes_received=0,
                uptime_seconds=200,
            )
        )
        db.add(
            WorkstationStateHistory(
                event_id=str(uuid4()),
                device_id=dev_id,
                recorded_at=old_hour + timedelta(minutes=5),
                idle_seconds=10.0,  # active sample
            )
        )
        db.add(
            WorkstationStateHistory(
                event_id=str(uuid4()),
                device_id=dev_id,
                recorded_at=old_hour + timedelta(minutes=25),
                idle_seconds=600.0,  # idle sample
            )
        )
        db.commit()

        before_energy = EnergyAnalyticsService.calculate_energy_savings(
            db, session, time_range="all", lab_id=lab_id, device_id=dev_id, granularity="daily"
        )
        before_report = ReportingService.build_report(
            db, session, category="WORKSTATION_ACTIVITY", time_range="all", lab_id=lab_id, device_id=dev_id
        )
        assert before_energy.total_energy_consumed_kwh > 0
        assert before_report.coverage.devices_with_period_evidence == 1
        assert before_report.coverage.data_coverage_percent == 100.0

        moved = roll_up(db)
        assert moved["telemetry"] >= 2
        assert moved["activity"] >= 2
        assert db.query(PCTelemetry).filter_by(device_id=dev_id).count() == 0
        assert db.query(WorkstationStateHistory).filter_by(device_id=dev_id).count() == 0
        rolled_row = db.query(WorkstationHourlyUsage).filter_by(device_id=dev_id).one()
        assert rolled_row.telemetry_samples == 2
        assert rolled_row.activity_samples == 2
        assert rolled_row.active_samples == 1

        after_energy = EnergyAnalyticsService.calculate_energy_savings(
            db, session, time_range="all", lab_id=lab_id, device_id=dev_id, granularity="daily"
        )
        after_report = ReportingService.build_report(
            db, session, category="WORKSTATION_ACTIVITY", time_range="all", lab_id=lab_id, device_id=dev_id
        )
        assert after_energy.total_energy_consumed_kwh > 0
        assert after_energy.active_duration_seconds == 1800.0
        assert after_energy.idle_duration_seconds > 0
        assert any(pt.energy_consumed_kwh > 0 for pt in after_energy.series)
        assert after_report.coverage.devices_with_period_evidence == 1
        assert after_report.coverage.data_coverage_percent == 100.0
        assert any("hourly usage rollups" in note.lower() for note in after_report.coverage.data_notes)


def test_hourly_rollup_avoids_double_counting_when_raw_hour_exists():
    lab_id = f"NODUP-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-NODUP-{uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    hour_with_raw = now - timedelta(hours=3)
    hour_only_rollup = now - timedelta(days=18)

    with SessionLocal() as db:
        lab = Lab(lab_id=lab_id, name=f"NoDup Lab {lab_id}")
        db.add(lab)
        db.add(
            Device(
                device_id=dev_id,
                pc_number="ND-1",
                device_name="NoDup PC",
                lab_id=lab_id,
                lab_name=lab.name,
                last_seen_at=now,
            )
        )
        db.commit()
        session, _ = _create_session(db, "nodup-admin", "SUPER_ADMIN", [lab_id])

        # Overlapping raw telemetry + DeviceSession (30m) + conflicting rollup in hour_with_raw
        db.add(
            PCTelemetry(
                event_id=str(uuid4()),
                device_id=dev_id,
                collected_at=hour_with_raw + timedelta(minutes=10),
                cpu_percent=30.0,
                memory_percent=40.0,
                disk_percent=20.0,
                bytes_sent=0,
                bytes_received=0,
                uptime_seconds=60,
            )
        )
        db.add(
            DeviceSession(
                session_id=str(uuid4()),
                device_id=dev_id,
                mode="STUDENT",
                started_at=hour_with_raw,
                ended_at=hour_with_raw + timedelta(minutes=30),
                duration_seconds=1800.0,
                status="ended",
            )
        )
        db.add(
            WorkstationHourlyUsage(
                device_id=dev_id,
                hour_start=hour_with_raw,
                telemetry_samples=5,
                cpu_total=150.0,
                cpu_max=50.0,
                memory_total=200.0,
                activity_samples=10,
                active_samples=10,  # would add extra 1800s if double-counted!
            )
        )
        # Non-overlapping historical rollup hour (all 10/10 active = 3600s)
        db.add(
            WorkstationHourlyUsage(
                device_id=dev_id,
                hour_start=hour_only_rollup,
                telemetry_samples=4,
                cpu_total=80.0,
                cpu_max=40.0,
                memory_total=160.0,
                activity_samples=4,
                active_samples=4,
            )
        )
        db.commit()

        result = EnergyAnalyticsService.calculate_energy_savings(
            db, session, time_range="all", lab_id=lab_id, device_id=dev_id
        )
        # Exact sum = 1800s (from raw session) + 3600s (from non-overlapping rollup) = 5400s
        assert result.active_duration_seconds == 5400.0


def test_hourly_rollup_caps_shutdown_saved_hours_on_wake():
    lab_id = f"SHUTROLL-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-SHUTROLL-{uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    exec_time = now - timedelta(days=20, hours=5)
    wake_hour = exec_time + timedelta(hours=2)

    with SessionLocal() as db:
        lab = Lab(lab_id=lab_id, name=f"ShutRoll Lab {lab_id}")
        db.add(lab)
        db.add(
            Device(
                device_id=dev_id,
                pc_number="SR-1",
                device_name="ShutRoll PC",
                lab_id=lab_id,
                lab_name=lab.name,
                last_seen_at=now,
            )
        )
        db.add(
            ShutdownEvent(
                event_id=f"EV-{uuid4().hex[:8]}",
                device_id=dev_id,
                candidate_at=exec_time - timedelta(minutes=2),
                executed_at=exec_time,
                completed_at=exec_time + timedelta(seconds=5),
                status="COMPLETED",
                reason="Unused past threshold",
            )
        )
        db.add(
            WorkstationHourlyUsage(
                device_id=dev_id,
                hour_start=wake_hour,
                telemetry_samples=2,
                cpu_total=20.0,
                cpu_max=15.0,
                memory_total=40.0,
                activity_samples=0,
                active_samples=0,
            )
        )
        db.commit()
        session, _ = _create_session(db, "shutroll-admin", "SUPER_ADMIN", [lab_id])

        result = EnergyAnalyticsService.calculate_energy_savings(
            db, session, time_range="all", lab_id=lab_id, device_id=dev_id
        )
        assert result.total_saved_hours == 2.0


def test_maintenance_fleet_endpoint_rbac_filtering_and_lifecycle():
    client = TestClient(app)
    lab_a = f"MAINT-A-{uuid4().hex[:6]}"
    lab_b = f"MAINT-B-{uuid4().hex[:6]}"
    dev_a = f"PC-MA-{uuid4().hex[:6]}"
    dev_b = f"PC-MB-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_a, name=f"Lab Alpha {lab_a}"))
        db.add(Lab(lab_id=lab_b, name=f"Lab Beta {lab_b}"))
        db.add(Device(device_id=dev_a, pc_number="A-01", device_name="Alpha 1", lab_id=lab_a, lab_name=f"Lab Alpha {lab_a}"))
        db.add(Device(device_id=dev_b, pc_number="B-01", device_name="Beta 1", lab_id=lab_b, lab_name=f"Lab Beta {lab_b}"))
        db.commit()
        _, lab_admin_tok = _create_session(db, "maint-labadmin", "LAB_ADMIN", [lab_a])
        _, assistant_tok = _create_session(db, "maint-assistant", "LAB_ASSISTANT", [lab_a])
        _, teacher_tok = _create_session(db, "maint-teacher", "SUBJECT_TEACHER", [lab_a])

    # Non-operational roles must be denied (403)
    for tok in (assistant_tok, teacher_tok):
        res = client.get("/api/v1/maintenance", headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 403

    headers = {"Authorization": f"Bearer {lab_admin_tok}"}
    create_res = client.post(
        f"/api/v1/devices/{dev_a}/maintenance",
        headers=headers,
        json={
            "issue_description": "SSD smart warning",
            "maintenance_date": "2026-12-01T10:00:00Z",
            "action_taken": "Ran smartctl and scheduled drive swap",
            "technician_identifier": "tech-sam",
            "resolution_status": "OPEN",
            "next_maintenance_date": "2026-12-12T10:00:00Z",
        },
    )
    assert create_res.status_code == 201
    record_id = create_res.json()["record_id"]

    # Create a record on lab_b directly using DB so scoping test checks cross-lab isolation
    with SessionLocal() as db:
        from backend.app.models.models import MaintenanceRecord

        db.add(
            MaintenanceRecord(
                record_id=str(uuid4()),
                device_id=dev_b,
                issue_description="Beta lab issue",
                maintenance_date=datetime(2026, 12, 1, tzinfo=timezone.utc),
                action_taken="Pending",
                technician_identifier="tech-beta",
                resolution_status="OPEN",
            )
        )
        db.commit()

    # LAB_ADMIN lists fleet maintenance -> sees ONLY dev_a enriched metadata
    list_res = client.get("/api/v1/maintenance", headers=headers)
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) == 1
    assert items[0]["device_id"] == dev_a
    assert items[0]["pc_number"] == "A-01"
    assert items[0]["lab_id"] == lab_a

    # LAB_ADMIN denied on unauthorized lab_b or dev_b
    assert client.get(f"/api/v1/maintenance?lab_id={lab_b}", headers=headers).status_code == 403
    assert client.get(f"/api/v1/maintenance?device_id={dev_b}", headers=headers).status_code == 403

    # Update status to RESOLVED and filter
    patch_res = client.patch(
        f"/api/v1/maintenance/{record_id}",
        headers=headers,
        json={"resolution_status": "RESOLVED", "action_taken": "Replaced NVMe SSD"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["resolution_status"] == "RESOLVED"
    assert client.get("/api/v1/maintenance?resolution_status=OPEN", headers=headers).json() == []
    assert len(client.get("/api/v1/maintenance?resolution_status=RESOLVED", headers=headers).json()) == 1
