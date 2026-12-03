"""Focused unit and integration tests for Phase E2 Energy Estimation API.

Verifies:
1. Valid energy calculation (deterministic formulas, explicit units).
2. Cost calculation with a configured tariff.
3. Cost unavailable (None) when no tariff is configured.
4. Rejection of invalid, negative durations, powers, or tariffs (422).
5. Rejection of NaN and infinite numeric values (422).
6. Missing telemetry handling (returns 400, never invents zero measurements).
7. Stale telemetry handling (returns 400, never silently treats as zero).
8. Fresh telemetry load-model interpolation.
9. Estimated versus hardware-measured provenance (MEASURED, is_calibrated=True).
10. Unknown device identifiers return 404.
11. Malformed requests return 422.
12. Separation of actual consumption from hypothetical potential savings.
13. Read-only safety invariant: endpoint cannot trigger or dispatch shutdowns.
14. Route aliasing (/api/v1/analytics/energy/estimate and /api/v1/energy/estimate).
"""

from datetime import datetime, timedelta, timezone
import os
from unittest.mock import patch
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import Device, Lab, PCTelemetry, ShutdownEvent
from backend.tests.test_energy_analytics import create_admin_session


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def admin_headers():
    with SessionLocal() as db:
        _, token = create_admin_session(db, f"energy-est-super-{uuid4().hex[:6]}", "SUPER_ADMIN", [])
    with TestClient(app) as registration_client:
        registration = registration_client.post(
            "/api/v1/devices/register",
            json={
                "device_id": "PC-ENERGY-TEST",
                "pc_number": "PC-ENERGY-TEST",
                "device_name": "Energy Test PC",
                "lab_name": "TEST-LAB",
            },
        )
    assert registration.status_code == 200
    return {
        "Authorization": f"Bearer {token}",
        "X-Device-Token": registration.json()["device_token"],
    }


def test_valid_energy_calculation_custom_watts(client, admin_headers):
    """Test valid energy calculation with custom power draw: 100W for 3600s = 0.1 kWh."""
    payload = {
        "duration_seconds": 3600.0,
        "power_watts": 100.0,
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    assert response.status_code == 200
    data = response.json()

    assert data["read_only"] is True
    assert data["is_calibrated"] is False
    assert "Uncalibrated" in data["profile_note"]

    consumption = data["consumption"]
    assert consumption["duration_seconds"] == 3600.0
    assert consumption["power_watts"] == 100.0
    assert consumption["energy_kwh"] == pytest.approx(0.1, abs=1e-6)
    assert consumption["measurement_type"] == "ESTIMATED"
    assert consumption["power_method"] == "PROFILE_CUSTOM"
    assert consumption["is_calibrated"] is False
    assert consumption["is_energy_measured"] is False
    assert data["potential_savings"] is None


def test_cost_calculation_with_configured_tariff(client, admin_headers):
    """Test cost calculation when a tariff is explicitly provided: 150W for 7200s @ 9.50/kWh."""
    payload = {
        "duration_seconds": 7200.0,
        "power_watts": 150.0,
        "tariff_per_kwh": 9.5,
        "currency": "INR",
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    assert response.status_code == 200
    data = response.json()

    # 150 W * 7200 s = 1,080,000 J / 3,600,000 = 0.3 kWh
    # 0.3 kWh * 9.50 = 2.85 INR
    consumption = data["consumption"]
    assert consumption["energy_kwh"] == pytest.approx(0.3, abs=1e-6)
    assert consumption["cost"] == pytest.approx(2.85, abs=1e-6)
    assert consumption["currency"] == "INR"


def test_cost_unavailable_when_no_tariff_configured(client, admin_headers):
    """Test that cost is cleanly None when neither request nor environment configures a tariff."""
    with patch.dict(os.environ, {"SMARTLAB_TARIFF_PER_KWH": ""}):
        payload = {
            "duration_seconds": 3600.0,
            "power_watts": 100.0,
        }
        response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
        assert response.status_code == 200
        data = response.json()

        consumption = data["consumption"]
        assert consumption["energy_kwh"] == pytest.approx(0.1, abs=1e-6)
        assert consumption["cost"] is None
        assert consumption["currency"] is None


def test_negative_values_rejected(client, admin_headers):
    """Test that negative durations, powers, or tariffs are rejected with 422."""
    # Negative duration
    res1 = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": -100.0, "power_watts": 50.0}, headers=admin_headers)
    assert res1.status_code == 422

    # Negative power
    res2 = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 100.0, "power_watts": -50.0}, headers=admin_headers)
    assert res2.status_code == 422

    # Negative tariff
    res3 = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 100.0, "power_watts": 50.0, "tariff_per_kwh": -5.0}, headers=admin_headers)
    assert res3.status_code == 422


def test_nan_and_infinity_rejected(client, admin_headers):
    """Test that non-finite numbers (NaN, Infinity) are rejected with 422."""
    headers = {"Content-Type": "application/json", **admin_headers}

    # Raw NaN token in JSON payload
    res_nan = client.post(
        "/api/v1/analytics/energy/estimate",
        content=b'{"duration_seconds": 3600.0, "power_watts": NaN}',
        headers=headers,
    )
    assert res_nan.status_code == 422

    # Raw Infinity token in JSON payload
    res_inf = client.post(
        "/api/v1/analytics/energy/estimate",
        content=b'{"duration_seconds": 3600.0, "power_watts": Infinity}',
        headers=headers,
    )
    assert res_inf.status_code == 422

    # Overflow float 1e400 parses to inf in json.loads
    res_overflow = client.post(
        "/api/v1/analytics/energy/estimate",
        content=b'{"duration_seconds": 3600.0, "power_watts": 1e400}',
        headers=headers,
    )
    assert res_overflow.status_code == 422


def test_missing_telemetry_for_registered_device(client, admin_headers):
    """Test that requesting telemetry-based estimation for a device without telemetry returns 400."""
    dev_id = f"PC-NOTEL-{uuid4().hex[:6]}"
    with SessionLocal() as db:
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-01",
            device_name="No-Telemetry PC",
            lab_name="Lab 1",
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()
    with TestClient(app) as registration_client:
        registration = registration_client.post(
            "/api/v1/devices/register",
            json={
                "device_id": dev_id,
                "pc_number": "PC-01",
                "device_name": "No-Telemetry PC",
                "lab_name": "Lab 1",
            },
        )
    assert registration.status_code == 200
    device_headers = {"X-Device-Token": registration.json()["device_token"]}
    headers = {**admin_headers, **device_headers}

    payload = {
        "device_id": dev_id,
        "duration_seconds": 3600.0,
        "use_telemetry": True,
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=headers)
    assert response.status_code == 400
    assert "Missing telemetry" in response.json()["detail"]


def test_stale_telemetry_rejected(client, admin_headers):
    """Test that telemetry older than 60 seconds is rejected and not treated as zero energy."""
    dev_id = f"PC-STALE-{uuid4().hex[:6]}"
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=180)

    with SessionLocal() as db:
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-01",
            device_name="Stale PC",
            lab_name="Lab 1",
            last_seen_at=stale_time,
        ))
        db.add(PCTelemetry(
            event_id=f"EV-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=stale_time,
            cpu_percent=25.0,
            memory_percent=40.0,
            disk_percent=50.0,
            bytes_sent=1000,
            bytes_received=1000,
            uptime_seconds=3600.0,
        ))
        db.commit()
    with TestClient(app) as registration_client:
        registration = registration_client.post(
            "/api/v1/devices/register",
            json={
                "device_id": dev_id,
                "pc_number": "PC-01",
                "device_name": "Stale PC",
                "lab_name": "Lab 1",
            },
        )
    assert registration.status_code == 200
    headers = {**admin_headers, "X-Device-Token": registration.json()["device_token"]}

    payload = {
        "device_id": dev_id,
        "duration_seconds": 3600.0,
        "use_telemetry": True,
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=headers)
    assert response.status_code == 400
    assert "Stale telemetry" in response.json()["detail"]


def test_fresh_telemetry_load_model_estimation(client, admin_headers):
    """Test telemetry load model estimation with fresh telemetry (CPU interpolation)."""
    dev_id = f"PC-FRESH-{uuid4().hex[:6]}"
    now_utc = datetime.now(timezone.utc)

    with SessionLocal() as db:
        db.add(Device(
            device_id=dev_id,
            pc_number="PC-01",
            device_name="Fresh PC",
            lab_name="Lab 1",
            last_seen_at=now_utc,
        ))
        db.add(PCTelemetry(
            event_id=f"EV-{uuid4().hex[:6]}",
            device_id=dev_id,
            collected_at=now_utc,
            cpu_percent=50.0,
            memory_percent=40.0,
            disk_percent=50.0,
            bytes_sent=1000,
            bytes_received=1000,
            uptime_seconds=3600.0,
        ))
        db.commit()
    with TestClient(app) as registration_client:
        registration = registration_client.post(
            "/api/v1/devices/register",
            json={
                "device_id": dev_id,
                "pc_number": "PC-01",
                "device_name": "Fresh PC",
                "lab_name": "Lab 1",
            },
        )
    assert registration.status_code == 200
    headers = {**admin_headers, "X-Device-Token": registration.json()["device_token"]}

    payload = {
        "device_id": dev_id,
        "duration_seconds": 3600.0,
        "use_telemetry": True,
        "tariff_per_kwh": 10.0,
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()

    # Default idle=65W, active=120W. At 50% CPU -> 65 + (55 * 0.5) = 92.5W.
    # 92.5 W * 3600 s / 3,600,000 = 0.0925 kWh
    # Cost = 0.0925 * 10 = 0.925
    consumption = data["consumption"]
    assert consumption["power_method"] == "TELEMETRY_LOAD_MODEL"
    assert consumption["power_watts"] == pytest.approx(92.5, abs=0.1)
    assert consumption["energy_kwh"] == pytest.approx(0.0925, abs=1e-4)
    assert consumption["cost"] == pytest.approx(0.925, abs=1e-4)
    assert consumption["is_calibrated"] is False
    assert consumption["is_energy_measured"] is False


def test_hardware_measured_provenance(client, admin_headers):
    """Test that providing measured_power_watts labels the result as MEASURED and calibrated."""
    payload = {
        "duration_seconds": 3600.0,
        "measured_power_watts": 85.0,
        "tariff_per_kwh": 8.0,
        "currency": "INR",
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    assert response.status_code == 200
    data = response.json()

    assert data["is_calibrated"] is True
    assert "Calibrated physical measurement" in data["profile_note"]

    consumption = data["consumption"]
    assert consumption["measurement_type"] == "MEASURED"
    assert consumption["power_method"] == "HARDWARE_MEASURED"
    assert consumption["is_calibrated"] is True
    assert consumption["is_energy_measured"] is True
    assert consumption["energy_kwh"] == pytest.approx(0.085, abs=1e-6)
    assert consumption["cost"] == pytest.approx(0.68, abs=1e-6)


def test_unknown_device_identifier_returns_403_for_token_mismatch(client, admin_headers):
    """Test that a valid token cannot claim an unknown or different device_id."""
    payload = {
        "device_id": f"NONEXISTENT-{uuid4().hex[:8]}",
        "duration_seconds": 3600.0,
        "power_watts": 100.0,
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    assert response.status_code == 403
    assert "does not match" in response.json()["detail"]


def test_malformed_request_returns_422(client, admin_headers):
    """Test that malformed requests (missing duration, invalid types, extra fields) return 422."""
    # Missing duration_seconds
    res1 = client.post("/api/v1/analytics/energy/estimate", json={"power_watts": 100.0}, headers=admin_headers)
    assert res1.status_code == 422

    # String where float expected
    res2 = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": "not-a-number"}, headers=admin_headers)
    assert res2.status_code == 422

    # Extra forbidden field
    res3 = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 100.0, "unauthorized_extra_field": 123}, headers=admin_headers)
    assert res3.status_code == 422


def test_separation_of_consumption_and_potential_savings(client, admin_headers):
    """Test that actual energy consumption is strictly separated from hypothetical avoided savings."""
    payload = {
        "duration_seconds": 3600.0,
        "power_watts": 100.0,
        "target_power_watts": 10.0,
        "tariff_per_kwh": 10.0,
        "currency": "INR",
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    assert response.status_code == 200
    data = response.json()

    # Actual consumption: 100W for 1hr = 0.1 kWh
    consumption = data["consumption"]
    assert consumption["energy_kwh"] == pytest.approx(0.1, abs=1e-6)
    assert consumption["cost"] == pytest.approx(1.0, abs=1e-6)

    # Hypothetical savings: delta = 90W for 1hr = 0.09 kWh
    savings = data["potential_savings"]
    assert savings is not None
    assert savings["current_power_watts"] == 100.0
    assert savings["target_power_watts"] == 10.0
    assert savings["delta_power_watts"] == 90.0
    assert savings["potential_savings_kwh"] == pytest.approx(0.09, abs=1e-6)
    assert savings["potential_cost_savings"] == pytest.approx(0.9, abs=1e-6)
    assert savings["currency"] == "INR"


def test_state_based_power_profile(client, admin_headers):
    """Test estimating power from recognized workstation states (IDLE, SLEEP, ACTIVE)."""
    # IDLE state (default 65W)
    res_idle = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 3600.0, "state": "IDLE"}, headers=admin_headers)
    assert res_idle.status_code == 200
    assert res_idle.json()["consumption"]["power_watts"] == 65.0
    assert res_idle.json()["consumption"]["power_method"] == "PROFILE_IDLE"

    # SLEEP state (default 2W)
    res_sleep = client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 3600.0, "state": "SLEEP"}, headers=admin_headers)
    assert res_sleep.status_code == 200
    assert res_sleep.json()["consumption"]["power_watts"] == 2.0
    assert res_sleep.json()["consumption"]["power_method"] == "PROFILE_SLEEP"


def test_endpoint_cannot_trigger_shutdown(client, admin_headers):
    """Safety Invariant Test: Verify that calling the energy estimation endpoint cannot trigger or dispatch shutdowns."""
    # Count initial shutdown events in DB
    with SessionLocal() as db:
        initial_shutdown_count = db.query(ShutdownEvent).count()

    # Call endpoint multiple times
    assert client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 3600.0, "power_watts": 120.0}, headers=admin_headers).status_code == 200
    assert client.post("/api/v1/analytics/energy/estimate", json={"duration_seconds": 7200.0, "state": "IDLE"}, headers=admin_headers).status_code == 200

    with SessionLocal() as db:
        final_shutdown_count = db.query(ShutdownEvent).count()

    # Invariant: Shutdown events count MUST remain unchanged
    assert final_shutdown_count == initial_shutdown_count

    # Safety feature flags must remain false
    from agent.app.core.config import AgentConfig
    agent_config = AgentConfig.from_environment()
    assert agent_config.shutdown_enabled is False
    assert agent_config.shutdown_execution_enabled is False

    assert os.getenv("SMARTLAB_SHUTDOWN_ENABLED", "false").lower() in {"0", "false", ""}
    assert os.getenv("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED", "false").lower() in {"0", "false", ""}


def test_route_aliasing(client, admin_headers):
    """Test that both /api/v1/analytics/energy/estimate and /api/v1/energy/estimate work identically."""
    payload = {"duration_seconds": 3600.0, "power_watts": 80.0}

    res1 = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    res2 = client.post("/api/v1/energy/estimate", json=payload, headers=admin_headers)

    assert res1.status_code == 200
    assert res2.status_code == 200
    assert res1.json()["consumption"] == res2.json()["consumption"]
