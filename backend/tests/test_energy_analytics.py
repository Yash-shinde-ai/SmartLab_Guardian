from datetime import datetime, timedelta, timezone
from uuid import uuid4
import hashlib
import secrets

import pytest
from starlette.testclient import TestClient

from backend.app.main import app
from backend.app.core.database import SessionLocal
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    ApplicationUsage,
    Device,
    DeviceSession,
    Lab,
    PCTelemetry,
    ShutdownEvent,
)


def create_admin_session(db, username: str, role: str, lab_ids: list[str]) -> tuple[AdminAccount, str]:
    admin = AdminAccount(
        admin_id=str(uuid4()),
        username=username,
        password_hash="scrypt$dummy",
        role=role,
        enabled=True,
    )
    db.add(admin)
    db.commit()

    for lid in lab_ids:
        db.add(AdminLabAssignment(
            assignment_id=str(uuid4()),
            admin_id=admin.admin_id,
            lab_id=lid,
            active=True,
        ))
    db.commit()

    raw_token = secrets.token_hex(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    session = AdminSession(
        admin_session_id=str(uuid4()),
        admin_id=admin.admin_id,
        device_id="TEST-PC",
        role=role,
        token_hash=token_hash,
        started_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        status="ACTIVE",
    )
    db.add(session)
    db.commit()
    return admin, raw_token


def test_energy_analytics_known_calculation():
    client = TestClient(app)
    lab_id = f"ENERGY-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-ENERGY-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        lab = Lab(lab_id=lab_id, name=f"Energy Lab {lab_id}")
        db.add(lab)
        device = Device(
            device_id=dev_id,
            pc_number="PC-01",
            device_name="Lab Workstation 01",
            lab_name=lab.name,
            lab_id=lab_id,
            last_seen_at=datetime.now(timezone.utc),
        )
        db.add(device)
        db.commit()

        # Seed an executed shutdown: duration = exactly 2 hours
        now = datetime.now(timezone.utc)
        exec_time = now - timedelta(hours=3)
        wake_time = now - timedelta(hours=1)

        db.add(ShutdownEvent(
            event_id=f"SHUT-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=exec_time - timedelta(minutes=2),
            executed_at=exec_time,
            completed_at=exec_time + timedelta(seconds=10),
            status="COMPLETED",
            reason="Unused after schedule",
        ))

        # Seed telemetry at wake_time
        db.add(PCTelemetry(
            event_id=f"TELEM-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=wake_time,
            cpu_percent=10.0,
            memory_percent=20.0,
            disk_percent=30.0,
            bytes_sent=100,
            bytes_received=200,
            uptime_seconds=60.0,
        ))
        db.commit()

        admin, token = create_admin_session(db, f"super-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        "/api/v1/analytics/energy",
        params={
            "lab_id": lab_id,
            "idle_wattage": 100.0,
            "standby_wattage": 0.0,
            "tariff_per_kwh": 0.20,
            "time_range": "all",
            "granularity": "weekly",
            "device_id": dev_id,
        },
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()

    assert data["is_estimated"] is True
    assert data["measurement_type"] == "ESTIMATED"
    assert data["total_labs"] == 1
    assert data["total_workstations"] == 1
    assert data["total_shutdown_events"] == 1
    # 2 hours duration: 100W * 2h / 1000 = 0.2 kWh
    assert pytest.approx(data["total_saved_hours"], abs=0.05) == 2.0
    assert pytest.approx(data["total_energy_saved_kwh"], abs=0.01) == 0.2
    # 0.2 kWh * 0.20 $/kWh = 0.04
    assert pytest.approx(data["total_cost_saved"], abs=0.01) == 0.04
    assert data["co2_avoided_kg"] is not None
    assert data["granularity"] == "weekly"
    assert "total_energy_consumed_kwh" in data
    assert "active_duration_seconds" in data
    assert "idle_duration_seconds" in data
    assert "background_work_duration_seconds" in data
    assert isinstance(data["series"], list)
    assert len(data["devices"]) == 1


def test_energy_analytics_empty_dataset():
    client = TestClient(app)
    empty_lab_id = f"EMPTY-ENERGY-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        lab = Lab(lab_id=empty_lab_id, name=f"Empty Energy Lab {empty_lab_id}")
        db.add(lab)
        db.commit()
        admin, token = create_admin_session(db, f"empty-{uuid4().hex[:4]}", "LAB_ADMIN", [empty_lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        f"/api/v1/analytics/energy?lab_id={empty_lab_id}",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_workstations"] == 0
    assert data["total_shutdown_events"] == 0
    assert data["total_saved_hours"] == 0.0
    assert data["total_energy_saved_kwh"] == 0.0
    assert data["total_cost_saved"] is None
    assert len(data["labs"]) == 1
    assert data["labs"][0]["total_devices"] == 0


def test_energy_analytics_missing_tariff_returns_null_cost(monkeypatch):
    monkeypatch.delenv("SMARTLAB_TARIFF_PER_KWH", raising=False)
    monkeypatch.delenv("SMARTLAB_TARIFF_CURRENCY", raising=False)
    client = TestClient(app)
    lab_id = f"NOTARIFF-LAB-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=f"No Tariff Lab {lab_id}"))
        db.commit()
        admin, token = create_admin_session(db, f"notariff-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        f"/api/v1/analytics/energy?lab_id={lab_id}",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["assumptions"]["tariff_per_kwh"] is None
    assert data["total_cost_saved"] is None


def test_energy_analytics_uses_shared_tariff_and_power_profile_with_request_precedence(monkeypatch):
    monkeypatch.setenv("SMARTLAB_TARIFF_PER_KWH", "12.5")
    monkeypatch.setenv("SMARTLAB_TARIFF_CURRENCY", "usd")
    monkeypatch.setenv("SMARTLAB_POWER_ACTIVE_WATTS", "150")
    monkeypatch.setenv("SMARTLAB_POWER_IDLE_WATTS", "70")
    monkeypatch.setenv("SMARTLAB_POWER_SLEEP_WATTS", "3")
    client = TestClient(app)
    lab_id = f"CONFIG-LAB-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.commit()
        _, token = create_admin_session(
            db,
            f"config-{uuid4().hex[:4]}",
            "SUPER_ADMIN",
            [lab_id],
        )

    headers = {"Authorization": f"Bearer {token}"}
    default_response = client.get(
        "/api/v1/analytics/energy",
        params={"lab_id": lab_id, "time_range": "all"},
        headers=headers,
    )
    override_response = client.get(
        "/api/v1/analytics/energy",
        params={
            "lab_id": lab_id,
            "time_range": "all",
            "tariff_per_kwh": 8.0,
            "currency": "eur",
        },
        headers=headers,
    )

    assert default_response.status_code == 200
    assert default_response.json()["assumptions"]["active_wattage"] == 150.0
    assert default_response.json()["assumptions"]["idle_wattage"] == 70.0
    assert default_response.json()["assumptions"]["standby_wattage"] == 3.0
    assert default_response.json()["assumptions"]["tariff_per_kwh"] == 12.5
    assert default_response.json()["assumptions"]["currency"] == "USD"
    assert override_response.status_code == 200
    assert override_response.json()["assumptions"]["tariff_per_kwh"] == 8.0
    assert override_response.json()["assumptions"]["currency"] == "EUR"


def test_energy_analytics_clips_intervals_and_ignores_out_of_period_evidence():
    client = TestClient(app)
    lab_id = f"WINDOW-LAB-{uuid4().hex[:6]}"
    active_device_id = f"PC-WINDOW-A-{uuid4().hex[:6]}"
    outside_device_id = f"PC-WINDOW-B-{uuid4().hex[:6]}"
    end = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1)
    start = end - timedelta(hours=1)

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=lab_id, active=True))
        db.flush()
        db.add_all([
            Device(
                device_id=active_device_id,
                pc_number=active_device_id,
                device_name=active_device_id,
                lab_name=lab_id,
                lab_id=lab_id,
            ),
            Device(
                device_id=outside_device_id,
                pc_number=outside_device_id,
                device_name=outside_device_id,
                lab_name=lab_id,
                lab_id=lab_id,
            ),
        ])
        db.add_all([
            DeviceSession(
                session_id=str(uuid4()),
                device_id=active_device_id,
                mode="ACTIVE",
                started_at=start - timedelta(minutes=30),
                ended_at=start + timedelta(minutes=30),
                status="ended",
            ),
            ApplicationUsage(
                event_id=str(uuid4()),
                device_id=active_device_id,
                process_name="python.exe",
                started_at=start + timedelta(minutes=10),
                ended_at=None,
            ),
            DeviceSession(
                session_id=str(uuid4()),
                device_id=outside_device_id,
                mode="ACTIVE",
                started_at=start - timedelta(hours=3),
                ended_at=start - timedelta(hours=2),
                status="ended",
            ),
            PCTelemetry(
                event_id=str(uuid4()),
                device_id=outside_device_id,
                collected_at=start - timedelta(hours=2),
                cpu_percent=10.0,
                memory_percent=20.0,
                disk_percent=30.0,
                bytes_sent=0,
                bytes_received=0,
                uptime_seconds=60.0,
            ),
        ])
        db.commit()
        _, token = create_admin_session(
            db,
            f"window-{uuid4().hex[:4]}",
            "SUPER_ADMIN",
            [lab_id],
        )

    response = client.get(
        "/api/v1/analytics/energy",
        params={
            "lab_id": lab_id,
            "time_range": "all",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    devices = {item["device_id"]: item for item in response.json()["devices"]}

    active = devices[active_device_id]
    assert active["active_duration_seconds"] == pytest.approx(1800.0)
    assert active["background_work_duration_seconds"] == pytest.approx(1800.0)
    assert active["idle_duration_seconds"] == 0.0
    assert active["energy_consumed_kwh"] == pytest.approx(0.12)

    outside = devices[outside_device_id]
    assert outside["active_duration_seconds"] == 0.0
    assert outside["background_work_duration_seconds"] == 0.0
    assert outside["idle_duration_seconds"] == 0.0
    assert outside["energy_consumed_kwh"] == 0.0


def test_energy_analytics_invalid_inputs_rejected():
    client = TestClient(app)
    with SessionLocal() as db:
        admin, token = create_admin_session(db, f"invalid-{uuid4().hex[:4]}", "SUPER_ADMIN", [])
    headers = {"Authorization": f"Bearer {token}"}

    # Negative idle wattage
    assert client.get("/api/v1/analytics/energy?idle_wattage=-10", headers=headers).status_code == 422
    # Negative standby wattage
    assert client.get("/api/v1/analytics/energy?standby_wattage=-5", headers=headers).status_code == 422
    # Standby > Idle
    assert client.get("/api/v1/analytics/energy?idle_wattage=20&standby_wattage=50", headers=headers).status_code == 400
    # Negative tariff
    assert client.get("/api/v1/analytics/energy?tariff_per_kwh=-1", headers=headers).status_code == 422
    # Invalid time range: start after end
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert client.get(f"/api/v1/analytics/energy?start_time={start}&end_time={end}", headers=headers).status_code == 400
    assert client.get("/api/v1/analytics/energy?granularity=hourly", headers=headers).status_code == 400
    future_end = (now + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert client.get(f"/api/v1/analytics/energy?end_time={future_end}", headers=headers).status_code == 400


def test_energy_analytics_overlapping_events_do_not_inflate_savings():
    client = TestClient(app)
    lab_id = f"OVERLAP-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-OVERLAP-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=f"Overlap Lab {lab_id}"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-OVERLAP",
            device_name="Overlap PC",
            lab_name=f"Overlap Lab {lab_id}",
            lab_id=lab_id,
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()

        # Two overlapping events for the same device:
        # Event 1: 10:00 to 12:00 (2 hrs)
        # Event 2: 11:00 to 13:00 (2 hrs)
        # Without merging: 4 hours. With merging: [10:00, 13:00] = 3 hours.
        base_time = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)
        ev1_time = base_time
        ev2_time = base_time + timedelta(hours=1)

        db.add(ShutdownEvent(
            event_id=f"EV1-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=ev1_time,
            executed_at=ev1_time,
            status="COMPLETED",
            reason="Unoccupied idle 1",
        ))
        db.add(ShutdownEvent(
            event_id=f"EV2-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=ev2_time,
            executed_at=ev2_time,
            status="COMPLETED",
            reason="Unoccupied idle 2",
        ))

        # Telemetry wake signal at 13:00
        wake_time = base_time + timedelta(hours=3)
        db.add(PCTelemetry(
            event_id=f"WAKE-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=wake_time,
            cpu_percent=10.0,
            memory_percent=10.0,
            disk_percent=10.0,
            bytes_sent=0,
            bytes_received=0,
            uptime_seconds=10.0,
        ))
        db.commit()
        admin, token = create_admin_session(db, f"overlap-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        "/api/v1/analytics/energy",
        params={
            "lab_id": lab_id,
            "idle_wattage": 100.0,
            "standby_wattage": 0.0,
            "time_range": "all",
            "end_time": (wake_time + timedelta(hours=1)).isoformat(),
        },
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    # Exactly 3.0 hours, proving overlap is merged
    assert pytest.approx(data["total_saved_hours"], abs=0.05) == 3.0
    assert pytest.approx(data["total_energy_saved_kwh"], abs=0.01) == 0.3


def test_energy_analytics_lab_scoping_and_unauthorized():
    client = TestClient(app)
    lab_allowed = f"ALLOWED-{uuid4().hex[:6]}"
    lab_forbidden = f"FORBIDDEN-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_allowed, name=f"Allowed {lab_allowed}"))
        db.add(Lab(lab_id=lab_forbidden, name=f"Forbidden {lab_forbidden}"))
        db.flush()
        allowed_device = Device(
            device_id=f"PC-ALLOWED-{uuid4().hex[:6]}",
            pc_number="PC-A",
            device_name="Allowed Device",
            lab_name=f"Allowed {lab_allowed}",
            lab_id=lab_allowed,
        )
        forbidden_device = Device(
            device_id=f"PC-FORBIDDEN-{uuid4().hex[:6]}",
            pc_number="PC-B",
            device_name="Forbidden Device",
            lab_name=f"Forbidden {lab_forbidden}",
            lab_id=lab_forbidden,
        )
        db.add_all([allowed_device, forbidden_device])
        db.commit()
        admin, token = create_admin_session(db, f"scoped-{uuid4().hex[:4]}", "LAB_ADMIN", [lab_allowed])
        forbidden_device_id = forbidden_device.device_id

    # 1. Unauthenticated request
    assert client.get("/api/v1/analytics/energy").status_code == 401

    headers = {"Authorization": f"Bearer {token}"}

    # 2. Accessing assigned lab succeeds
    res = client.get(f"/api/v1/analytics/energy?lab_id={lab_allowed}", headers=headers)
    assert res.status_code == 200

    # 3. Accessing unassigned lab fails with 403
    res_forbidden = client.get(f"/api/v1/analytics/energy?lab_id={lab_forbidden}", headers=headers)
    assert res_forbidden.status_code == 403
    assert "access denied" in res_forbidden.json()["detail"].lower()

    # 4. Device filter outside the assigned lab is denied identically
    res_device_forbidden = client.get(
        f"/api/v1/analytics/energy?device_id={forbidden_device_id}",
        headers=headers,
    )
    assert res_device_forbidden.status_code == 403


def test_energy_analytics_period_crossing_start_and_end():
    client = TestClient(app)
    lab_id = f"PERIOD-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-PERIOD-{uuid4().hex[:6]}"

    # Reporting window: 10:00 to 14:00 (4 hours window)
    window_start = datetime(2026, 10, 2, 10, 0, 0, tzinfo=timezone.utc)
    window_end = datetime(2026, 10, 2, 14, 0, 0, tzinfo=timezone.utc)

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=f"Period Lab {lab_id}"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-PERIOD-01",
            device_name="Period PC",
            lab_name=f"Period Lab {lab_id}",
            lab_id=lab_id,
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()

        # Event 1 crosses the START boundary:
        # Executed at 08:00 (2h before window_start), wake telemetry at 12:00 (2h after window_start)
        # Expected eligible interval inside [10:00, 14:00] is [10:00, 12:00] = 2.0 hours.
        db.add(ShutdownEvent(
            event_id=f"CROSS-START-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=window_start - timedelta(hours=2, minutes=5),
            executed_at=window_start - timedelta(hours=2),
            status="COMPLETED",
            reason="Nightly shutdown crossing into morning",
        ))
        db.add(PCTelemetry(
            event_id=f"WAKE1-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=window_start + timedelta(hours=2),
            cpu_percent=5.0,
            memory_percent=10.0,
            disk_percent=10.0,
            bytes_sent=0,
            bytes_received=0,
            uptime_seconds=30.0,
        ))

        # Event 2 crosses the END boundary:
        # Executed at 13:00 (1h before window_end), wake telemetry at 16:00 (2h after window_end)
        # Expected eligible interval inside [10:00, 14:00] is [13:00, 14:00] = 1.0 hour.
        db.add(ShutdownEvent(
            event_id=f"CROSS-END-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=window_end - timedelta(hours=1, minutes=5),
            executed_at=window_end - timedelta(hours=1),
            status="COMPLETED",
            reason="Midday shutdown crossing past period end",
        ))
        db.add(PCTelemetry(
            event_id=f"WAKE2-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=window_end + timedelta(hours=2),
            cpu_percent=5.0,
            memory_percent=10.0,
            disk_percent=10.0,
            bytes_sent=0,
            bytes_received=0,
            uptime_seconds=30.0,
        ))
        db.commit()
        admin, token = create_admin_session(db, f"period-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        "/api/v1/analytics/energy",
        params={
            "lab_id": lab_id,
            "start_time": window_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_time": window_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "idle_wattage": 100.0,
            "standby_wattage": 0.0,
        },
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    # Event 1 contributes 2.0h (10:00 to 12:00); Event 2 contributes 1.0h (13:00 to 14:00)
    # Total saved hours = 3.0h
    assert pytest.approx(data["total_saved_hours"], abs=0.05) == 3.0
    assert pytest.approx(data["total_energy_saved_kwh"], abs=0.01) == 0.3


def test_energy_analytics_simulated_and_unconfirmed_events_excluded():
    client = TestClient(app)
    lab_id = f"SIM-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-SIM-{uuid4().hex[:6]}"
    base_time = datetime(2026, 10, 3, 10, 0, 0, tzinfo=timezone.utc)

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=f"Sim Lab {lab_id}"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-SIM-01",
            device_name="Sim PC",
            lab_name=f"Sim Lab {lab_id}",
            lab_id=lab_id,
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()

        # 1. Event marked with status="SIMULATED"
        db.add(ShutdownEvent(
            event_id=f"SIM1-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=base_time,
            executed_at=base_time,
            status="SIMULATED",
            reason="Mock simulation run",
        ))

        # 2. Event with reason containing "SIMULATED"
        db.add(ShutdownEvent(
            event_id=f"SIM2-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=base_time + timedelta(hours=1),
            executed_at=base_time + timedelta(hours=1),
            status="COMPLETED",
            reason="SIMULATED_TEST_RUN",
        ))

        # 3. Incomplete execution attempt: status="EXECUTING"
        db.add(ShutdownEvent(
            event_id=f"INCOMPLETE-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=base_time + timedelta(hours=2),
            executed_at=base_time + timedelta(hours=2),
            status="EXECUTING",
            reason="Command dispatch attempted but crashed before completion",
        ))

        # 4. Cancelled shutdown
        db.add(ShutdownEvent(
            event_id=f"CANCELLED-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=base_time + timedelta(hours=3),
            status="CANCELLED",
            reason="User moved mouse during countdown",
        ))
        db.commit()
        admin, token = create_admin_session(db, f"sim-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        "/api/v1/analytics/energy",
        params={
            "lab_id": lab_id,
            "time_range": "all",
            "end_time": (base_time + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    # None of these should count as verified shutdowns or generate kWh savings
    assert data["total_shutdown_events"] == 0
    assert data["total_saved_hours"] == 0.0
    assert data["total_energy_saved_kwh"] == 0.0
    # Simulated events should be tracked separately
    assert data["simulated_events_count"] == 2


def test_energy_analytics_offline_device_without_shutdown_event_yields_zero():
    client = TestClient(app)
    lab_id = f"OFFLINE-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-OFFLINE-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=f"Offline Lab {lab_id}"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-OFFLINE-01",
            device_name="Offline PC",
            lab_name=f"Offline Lab {lab_id}",
            lab_id=lab_id,
            last_seen_at=datetime.now(timezone.utc) - timedelta(days=2),
        ))
        # Telemetry stopped 2 days ago, but NO ShutdownEvent was ever executed
        db.add(PCTelemetry(
            event_id=f"LAST-SEEN-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=datetime.now(timezone.utc) - timedelta(days=2),
            cpu_percent=5.0,
            memory_percent=10.0,
            disk_percent=10.0,
            bytes_sent=0,
            bytes_received=0,
            uptime_seconds=100.0,
        ))
        db.commit()
        admin, token = create_admin_session(db, f"offline-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        f"/api/v1/analytics/energy?lab_id={lab_id}&time_range=all",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    # Missing heartbeats must NEVER be inferred as a shutdown!
    assert data["total_shutdown_events"] == 0
    assert data["total_saved_hours"] == 0.0
    assert data["total_energy_saved_kwh"] == 0.0


def test_energy_analytics_cross_lab_denial_writes_audit_log():
    from backend.app.models.models import AuthorizationAuditEvent

    client = TestClient(app)
    lab_own = f"OWN-{uuid4().hex[:6]}"
    lab_other = f"OTHER-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_own, name=f"Own Lab {lab_own}"))
        db.add(Lab(lab_id=lab_other, name=f"Other Lab {lab_other}"))
        db.commit()
        admin, token = create_admin_session(db, f"audit-{uuid4().hex[:4]}", "LAB_ADMIN", [lab_own])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(f"/api/v1/analytics/energy?lab_id={lab_other}", headers=headers)
    assert res.status_code == 403

    # Verify that an AuthorizationAuditEvent was recorded
    with SessionLocal() as db:
        audit_event = db.query(AuthorizationAuditEvent).filter_by(
            admin_id=admin.admin_id,
            resource_type="LAB",
            resource_id=lab_other,
            result="DENIED",
        ).first()
        assert audit_event is not None
        assert audit_event.resource_lab_id == lab_other


def test_energy_analytics_super_admin_nonexistent_lab_returns_404():
    client = TestClient(app)
    with SessionLocal() as db:
        admin, token = create_admin_session(db, f"super-{uuid4().hex[:4]}", "SUPER_ADMIN", [])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get("/api/v1/analytics/energy?lab_id=NONEXISTENT-LAB-999", headers=headers)
    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()


def test_energy_analytics_verification_transparency_and_co2_metadata():
    client = TestClient(app)
    lab_id = f"METRIC-LAB-{uuid4().hex[:6]}"
    dev_id = f"PC-METRIC-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add(Lab(lab_id=lab_id, name=f"Metric Lab {lab_id}"))
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-METRIC-01",
            device_name="Metric PC",
            lab_name=f"Metric Lab {lab_id}",
            lab_id=lab_id,
            last_seen_at=datetime.now(timezone.utc),
        ))
        # Add a confirmed completed shutdown event
        now = datetime.now(timezone.utc)
        exec_time = now - timedelta(hours=2)
        db.add(ShutdownEvent(
            event_id=f"DISPATCH-{uuid4().hex[:6]}",
            device_id=dev_id,
            candidate_at=exec_time - timedelta(minutes=2),
            executed_at=exec_time,
            completed_at=exec_time + timedelta(seconds=5),
            status="COMPLETED",
            reason="Unused post schedule",
        ))
        db.add(PCTelemetry(
            event_id=f"WAKE-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=now - timedelta(hours=1),
            cpu_percent=10.0,
            memory_percent=10.0,
            disk_percent=10.0,
            bytes_sent=0,
            bytes_received=0,
            uptime_seconds=30.0,
        ))
        db.commit()
        admin, token = create_admin_session(db, f"metric-{uuid4().hex[:4]}", "SUPER_ADMIN", [lab_id])

    headers = {"Authorization": f"Bearer {token}"}
    res = client.get(
        f"/api/v1/analytics/energy?lab_id={lab_id}&time_range=all",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()

    # 1. Verification flags: must NOT claim physical power-off or measured energy
    assert data["physically_verified_power_off"] is False
    assert data["is_energy_measured"] is False
    assert data["verification_status"] == "COMMAND_DISPATCHED_ESTIMATE"
    assert "Physical power-off and actual electricity consumption have not been measured" in data["verification_note"]
    assert data["energy_metric_type"] == "ESTIMATED_POTENTIAL_AVOIDED"
    assert data["is_estimated"] is True

    # 2. Workstation level verification flags
    ws = data["labs"][0]["workstations"][0]
    assert ws["physically_verified_power_off"] is False
    assert ws["is_energy_measured"] is False
    assert ws["shutdown_commands_dispatched_count"] == 1
    assert ws["potential_energy_avoided_kwh"] > 0.0

    # 3. CEA CO2 Baseline Database official metadata (User Guide Version 19.0 Table 1)
    assumptions = data["assumptions"]
    assert assumptions["co2_factor_kg_per_kwh"] == 0.82
    assert "Central Electricity Authority (CEA)" in assumptions["co2_source_reference"]
    assert assumptions["co2_database_version"] == "Version 19.0"
    assert "FY 2022-23" in assumptions["co2_reporting_year"]
    assert assumptions["co2_includes_renewables"] is False
    assert "Weighted Average" in assumptions["co2_metric_type"]
    assert "excluding" in assumptions["co2_metric_type"].lower()
    assert "User_Guide__Version_19.0.pdf" in assumptions["co2_official_url"]

    # 4. Missing tariff must remain null / unavailable
    assert assumptions["tariff_per_kwh"] is None
    assert data["total_cost_saved"] is None
    assert data["total_potential_cost_avoided"] is None

    # 5. Alternate CEA Version 19.0 guide factors
    # 0.716 tCO2/MWh: weighted average including renewables
    res_incl = client.get(
        f"/api/v1/analytics/energy?lab_id={lab_id}&time_range=all&co2_factor=0.716",
        headers=headers,
    )
    assert res_incl.status_code == 200
    assump_incl = res_incl.json()["assumptions"]
    assert assump_incl["co2_includes_renewables"] is True
    assert "including" in assump_incl["co2_metric_type"].lower()

    # 0.919 tCO2/MWh: 50% OM / 50% BM Combined Margin
    res_cm = client.get(
        f"/api/v1/analytics/energy?lab_id={lab_id}&time_range=all&co2_factor=0.919",
        headers=headers,
    )
    assert res_cm.status_code == 200
    assump_cm = res_cm.json()["assumptions"]
    assert assump_cm["co2_includes_renewables"] is True
    assert "Combined Margin" in assump_cm["co2_metric_type"]


