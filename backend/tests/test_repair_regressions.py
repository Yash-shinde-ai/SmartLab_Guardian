"""Targeted regression tests for repaired backend auth, shutdown, policy, maintenance, reporting, security, and attendance bugs."""

from datetime import date, datetime, time, timedelta, timezone
import json
import uuid

from fastapi.testclient import TestClient

from backend.app.api.agent_control import device_lab, within_shutdown_window
from backend.app.core.database import SessionLocal
from backend.app.main import app, evaluate_device_intelligence
from backend.app.models.models import (
    AdminLabAssignment,
    Alert,
    DecisionEvent,
    Device,
    DeviceSession,
    Lab,
    LabSchedule,
    MaintenanceRecord,
    MonitoringPolicy,
    PCTelemetry,
    ShutdownEvent,
    WorkstationOverride,
)
from backend.app.schemas.workstation_enrollment import WorkstationUpdate
from backend.app.services.auth import AuthService
from backend.app.services.device_auth import _lookup_device_by_presented_token, issue_token_for_device
from backend.app.services.energy_analytics import _bucket_boundaries
from backend.app.services.maintenance import MaintenanceService
from backend.app.services.workstation_enrollment import update_workstation


def _make_super_admin_headers(db, client: TestClient, username: str) -> tuple[str, dict[str, str], str]:
    from backend.app.models.models import AdminAccount

    auth = AuthService()
    acc = db.query(AdminAccount).filter_by(username=username).first()
    if acc is None:
        acc = auth.create_account(db, username, "correct horse battery staple admin", "SUPER_ADMIN")
        db.commit()
    res = client.post("/api/v1/auth/browser/login", json={"username": username, "password": "correct horse battery staple admin"})
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    session = auth.get_session(db, token)
    return acc.admin_id, {"Authorization": f"Bearer {token}"}, session.admin_session_id


def test_device_auth_blocks_legacy_token_once_enrolled_and_blocks_short_env_tokens(monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    dev_id = f"REG-AUTH-{suffix}"
    lab_id = f"REG-LAB-{suffix}"
    legacy_token = "a" * 40
    short_id = f"REG-SHORT-{suffix}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        dev = Device(device_id=dev_id, pc_number="01", device_name="PC-01", lab_name=lab_id, lab_id=lab_id)
        short_dev = Device(device_id=short_id, pc_number="02", device_name="PC-02", lab_name=lab_id, lab_id=lab_id)
        db.add_all([dev, short_dev])
        raw_db_token, _ = issue_token_for_device(dev)
        db.commit()

        monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({dev_id: legacy_token, short_id: "too-short"}))
        # Legacy env token must be refused once DB credential exists
        assert _lookup_device_by_presented_token(legacy_token, db) is None
        assert _lookup_device_by_presented_token(raw_db_token, db) is not None
        # Short env token (<32 chars) must also be refused
        assert _lookup_device_by_presented_token("too-short", db) is None


def test_browser_visits_reject_decommissioned_workstation(monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    dev_id = f"REG-DEC-{suffix}"
    lab_id = f"REG-DECLAB-{suffix}"
    token = "d" * 40
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", json.dumps({dev_id: token}))

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.add(Device(
            device_id=dev_id,
            pc_number="03",
            device_name="PC-03",
            lab_name=lab_id,
            lab_id=lab_id,
            decommissioned_at=datetime.now(timezone.utc),
        ))
        db.commit()

    client = TestClient(app)
    res = client.get(
        "/api/v1/browser-visits/policy",
        params={"device_id": dev_id},
        headers={"X-SmartLab-Browser-Token": token},
    )
    assert res.status_code == 403


def test_within_shutdown_window_uses_utc_and_device_lab_falls_back_to_lab_name():
    now_utc = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)
    policy = MonitoringPolicy(
        policy_id=str(uuid.uuid4()),
        lab_id="LAB-UTC",
        policy_name="UTC Window",
        version=1,
        effective_from=now_utc - timedelta(hours=1),
        idle_threshold_seconds=600,
        warning_duration_seconds=30,
        protected_workloads="",
        allowed_shutdown_start=time(13, 0),
        allowed_shutdown_end=time(15, 0),
        created_by="admin-1",
    )
    assert within_shutdown_window(policy, now_utc) is True
    assert within_shutdown_window(policy, now_utc + timedelta(hours=3)) is False

    suffix = uuid.uuid4().hex[:8]
    lab_id = f"CANON-{suffix}"
    lab_name = f"Canonical Lab {suffix}"
    dev_id = f"REG-FALLBACK-{suffix}"
    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_name, active=True))
        dev = Device(device_id=dev_id, pc_number="04", device_name="PC-04", lab_name=lab_name, lab_id=None)
        db.add(dev)
        db.commit()
        resolved = device_lab(db, dev)
        assert resolved is not None
        assert resolved.lab_id == lab_id


def test_admin_cancel_allows_idempotent_agent_cancel_and_update_workstation_assigns_missing_lab(monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"REG-CLAB-{suffix}"
    lab_name = f"Cancel Lab {suffix}"
    dev_id = f"REG-CAN-{suffix}"
    legacy_id = f"REG-LEG-{suffix}"
    token = "c" * 40
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({dev_id: token}))

    client = TestClient(app)
    with SessionLocal() as db:
        admin_id, headers, admin_session_id = _make_super_admin_headers(db, client, f"reg-admin-{suffix}")
        db.add(Lab(lab_id=lab_id, name=lab_name, active=True))
        db.add(Device(device_id=dev_id, pc_number="05", device_name="PC-05", lab_name=lab_name, lab_id=lab_id))
        legacy_dev = Device(device_id=legacy_id, pc_number="06", device_name="PC-06", lab_name="Unmapped", lab_id=None)
        db.add(legacy_dev)
        session_id = str(uuid.uuid4())
        db.add(DeviceSession(session_id=session_id, device_id=dev_id, mode="USER", started_at=datetime.now(timezone.utc) - timedelta(minutes=15), status="active"))
        event_id = str(uuid.uuid4())
        db.add(ShutdownEvent(
            event_id=event_id,
            device_id=dev_id,
            device_session_id=session_id,
            candidate_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            countdown_started_at=datetime.now(timezone.utc),
            status="CANCELLED",
            reason="LONG_IDLE",
            cancellation_reason="ADMIN_CANCELLED",
        ))
        db.commit()

        # Agent reporting CANCELLED after admin already cancelled must succeed idempotently (not 409)
        cancel_res = client.post(
            f"/api/v1/agent/{dev_id}/shutdown",
            headers={"X-SmartLab-Agent-Token": token},
            json={
                "event_id": event_id,
                "device_id": dev_id,
                "device_session_id": session_id,
                "candidate_at": datetime.now(timezone.utc).isoformat(),
                "status": "CANCELLED",
                "reason": "LONG_IDLE",
                "cancellation_reason": "SAFETY_CHECK_FAILED",
            },
        )
        assert cancel_res.status_code == 202
        assert cancel_res.json()["status"] == "CANCELLED"

        # Non-UTC aware started_at (as returned by non-UTC Postgres sessions) must compute accurate duration
        from types import SimpleNamespace
        from backend.app.main import DeviceSessionEnd, end_device_session

        non_utc = timezone(timedelta(hours=-5))
        now_utc = datetime.now(timezone.utc)
        started_local = (now_utc - timedelta(minutes=10)).astimezone(non_utc)
        fake_session = SimpleNamespace(
            session_id="sess-tz",
            device_id=dev_id,
            started_at=started_local,
            ended_at=None,
            duration_seconds=None,
            status="active",
        )

        class _TzDb:
            def get(self, _model, pk):
                return fake_session if pk == "sess-tz" else None

            def commit(self):
                return None

            def refresh(self, *_a):
                return None

        tz_device = db.get(Device, dev_id)
        end_device_session(
            "sess-tz",
            DeviceSessionEnd(event_id=str(uuid.uuid4()), ended_at=now_utc.timestamp(), status="ended"),
            authenticated_device=tz_device,
            db=_TzDb(),
        )
        assert 595 <= (fake_session.duration_seconds or 0) <= 605

        # update_workstation on device with lab_id=None must assign canonical lab_id without 409
        auth = AuthService()
        admin_sess = auth.get_session(db, headers["Authorization"].removeprefix("Bearer "))
        updated = update_workstation(
            db,
            admin_sess,
            legacy_dev,
            WorkstationUpdate(device_name="PC-06", hostname="pc06", details="Assigned", lab_id=lab_id),
        )
        assert updated.lab_id == lab_id
        assert updated.lab_name == lab_name


def test_expired_override_does_not_shadow_valid_override_and_revise_rejects_inverted_window():
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"REG-OVLAB-{suffix}"
    dev_id = f"REG-OVDEV-{suffix}"
    client = TestClient(app)

    with SessionLocal() as db:
        admin_id, headers, admin_session_id = _make_super_admin_headers(db, client, f"reg-ov-admin-{suffix}")
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        dev = Device(device_id=dev_id, pc_number="07", device_name="PC-07", lab_name=lab_id, lab_id=lab_id, last_seen_at=datetime.now(timezone.utc))
        db.add(dev)
        now = datetime.now(timezone.utc)
        # Stale ACTIVE override that already expired yesterday
        db.add(WorkstationOverride(
            override_id=str(uuid.uuid4()),
            device_id=dev_id,
            admin_session_id=admin_session_id,
            reason="Expired hold",
            started_at=now - timedelta(days=2),
            expires_at=now - timedelta(days=1),
            status="ACTIVE",
        ))
        # Newer still-valid ACTIVE override
        valid_id = str(uuid.uuid4())
        db.add(WorkstationOverride(
            override_id=valid_id,
            device_id=dev_id,
            admin_session_id=admin_session_id,
            reason="Valid hold",
            started_at=now - timedelta(minutes=5),
            expires_at=now + timedelta(hours=2),
            status="ACTIVE",
        ))
        db.commit()

        intel = evaluate_device_intelligence(db, dev)
        assert intel.reason == "ADMIN_OVERRIDE"
        assert intel.evidence.get("override_id") == valid_id

        # Scheduled future policy revision with earlier effective_from must be rejected with 400
        create_res = client.post("/api/v1/policies", headers=headers, json={
            "lab_id": lab_id,
            "policy_name": f"FutureRule-{suffix}",
            "effective_from": (now + timedelta(hours=4)).isoformat(),
            "idle_threshold_seconds": 1200,
            "warning_duration_seconds": 60,
            "protected_workloads": ["python.exe"],
            "enabled": True,
        })
        assert create_res.status_code == 200
        pol_id = create_res.json()["policy_id"]
        bad_rev = client.put(f"/api/v1/policies/{pol_id}", headers=headers, json={
            "lab_id": lab_id,
            "policy_name": f"FutureRule-{suffix}",
            "effective_from": (now + timedelta(hours=1)).isoformat(),
            "idle_threshold_seconds": 900,
            "warning_duration_seconds": 60,
            "protected_workloads": ["python.exe"],
            "enabled": True,
        })
        assert bad_rev.status_code == 400


def test_overview_keeps_latest_decision_within_dedup_window_and_security_handles_mixed_timezones():
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"REG-OVW-{suffix}"
    dev_id = f"REG-OVWPC-{suffix}"
    client = TestClient(app)

    with SessionLocal() as db:
        admin_id, headers, _ = _make_super_admin_headers(db, client, f"reg-ovw-admin-{suffix}")
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        now = datetime.now(timezone.utc)
        db.add(Device(device_id=dev_id, pc_number="08", device_name="PC-08", lab_name=lab_id, lab_id=lab_id, last_seen_at=now))
        db.add(DecisionEvent(
            event_id=str(uuid.uuid4()),
            device_id=dev_id,
            state="IDLE",
            decision="KEEP_ON",
            reason="IDLE_BELOW_THRESHOLD",
            recorded_at=now - timedelta(seconds=90),
        ))
        db.commit()

        ovw = client.get("/api/v1/admin/overview", headers=headers)
        assert ovw.status_code == 200
        row = next(d for d in ovw.json()["devices"] if d["device_id"] == dev_id)
        assert row["online"] is True
        assert row["latest_decision"] is not None
        assert row["latest_decision"]["state"] == "IDLE"

        # Mixed naive start_time and aware end_time must not raise TypeError 500
        sec_res = client.get(
            "/api/v1/security/events",
            headers=headers,
            params={
                "start_time": (now - timedelta(hours=2)).replace(tzinfo=None).isoformat(),
                "end_time": (now + timedelta(minutes=5)).isoformat(),
            },
        )
        assert sec_res.status_code == 200


def test_attendance_not_started_counts_and_maintenance_service_canonical_lookup():
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"REG-MAINT-{suffix}"
    lab_name = f"Maintenance Lab {suffix}"
    dev_id = f"WS-{suffix}"
    client = TestClient(app)

    with SessionLocal() as db:
        admin_id, headers, _ = _make_super_admin_headers(db, client, f"reg-maint-admin-{suffix}")
        db.add(Lab(lab_id=lab_id, name=lab_name, active=True))
        dev = Device(device_id=dev_id, pc_number="09", device_name="WS 09", lab_name=lab_name, lab_id=None)
        db.add(dev)
        future_day = (datetime.now().astimezone() + timedelta(days=2)).date()
        sched_id = str(uuid.uuid4())
        db.add(LabSchedule(
            schedule_id=sched_id,
            lab_id=lab_id,
            schedule_name="Future Class",
            schedule_date=future_day,
            start_time=time(9, 0),
            end_time=time(10, 0),
            enabled=True,
        ))
        db.commit()

        assert client.put(f"/api/v1/schedules/{sched_id}/roster", headers=headers, json={"entries": [{"windows_user": "student10"}]}).status_code == 200
        att = client.get(f"/api/v1/attendance?schedule_id={sched_id}&date={future_day.isoformat()}", headers=headers)
        assert att.status_code == 200
        att_data = att.json()
        assert att_data["counts"].get("NOT_STARTED") == 1
        assert att_data["students"][0]["last_seen"] is None
        assert att_data["students"][0]["signed_in_at"] is None

        # MaintenanceService._audit resolves canonical Lab even when device.lab_id is None, and assistant_context matches WS-<suffix>
        from backend.app.schemas.maintenance import MaintenanceRecordCreate

        auth = AuthService()
        admin_sess = auth.get_session(db, headers["Authorization"].removeprefix("Bearer "))
        rec = MaintenanceService().create(
            db,
            dev_id,
            MaintenanceRecordCreate(
                issue_description="RAM reseat required",
                maintenance_date=datetime.now(timezone.utc),
                action_taken="Reseated DIMM slot A2",
                technician_identifier="tech-01",
                resolution_status="RESOLVED",
            ),
            admin_sess,
        )
        assert rec.device_id == dev_id
        ctx = MaintenanceService.assistant_context(db, f"What maintenance was done on workstation {dev_id}?", admin_sess)
        assert ctx is not None and "Reseated DIMM slot A2" in ctx[0]


def test_energy_analytics_and_reporting_bucket_boundaries():
    suffix = uuid.uuid4().hex[:8]
    lab_id = f"REG-ENG-{suffix}"
    lab_name = f"Energy Lab {suffix}"
    active_id = f"REG-ENG-OK-{suffix}"
    decomm_id = f"REG-ENG-DEC-{suffix}"
    client = TestClient(app)

    with SessionLocal() as db:
        _, headers, _ = _make_super_admin_headers(db, client, f"reg-eng-admin-{suffix}")
        db.add(Lab(lab_id=lab_id, name=lab_name, active=True))
        db.add(Device(device_id=active_id, pc_number="10", device_name="PC-10", lab_name=lab_name, lab_id=None))
        db.add(Device(
            device_id=decomm_id,
            pc_number="11",
            device_name="PC-11",
            lab_name=lab_name,
            lab_id=lab_id,
            decommissioned_at=datetime.now(timezone.utc),
        ))
        start = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc)
        buckets = _bucket_boundaries(start, end, "daily")
        assert len(buckets) >= 2
        exact_boundary = buckets[0][1]
        db.add(Alert(
            alert_id=str(uuid.uuid4()),
            device_id=active_id,
            lab_id=lab_id,
            title="Boundary Alert",
            description="Created on exact day boundary",
            severity="WARNING",
            category="System",
            status="OPEN",
            source="Test",
            created_at=exact_boundary,
        ))
        db.commit()

        energy = client.get(f"/api/v1/analytics/energy?lab_id={lab_id}", headers=headers)
        assert energy.status_code == 200
        energy_json = energy.json()
        assert energy_json["total_workstations"] == 1
        assert [d["device_id"] for d in energy_json["devices"]] == [active_id]
        assert energy_json["labs"][0]["total_devices"] == 1

        report = client.get(
            "/api/v1/analytics/reports",
            headers=headers,
            params={
                "category": "ALERTS_INCIDENTS",
                "lab_id": lab_id,
                "time_range": "custom",
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
                "granularity": "daily",
            },
        )
        assert report.status_code == 200
        trend = report.json()["trend_series"]
        assert sum(pt["primary_value"] for pt in trend) == 1.0
