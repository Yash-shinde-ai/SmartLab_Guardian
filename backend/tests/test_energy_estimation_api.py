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
9. Caller-supplied wattage is never treated as trusted measurement evidence.
10. Unknown device identifiers return 404.
11. Malformed requests return 422.
12. Separation of actual consumption from hypothetical potential savings.
13. Read-only safety invariant: endpoint cannot trigger or dispatch shutdowns.
14. Device-route aliasing and separate administrator authentication.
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
    device_id = f"PC-ENERGY-{uuid4().hex[:8]}"
    with TestClient(app) as registration_client:
        registration = registration_client.post(
            "/api/v1/devices/register",
            json={
                "device_id": device_id,
                "pc_number": device_id,
                "device_name": "Energy Test PC",
                "lab_name": "TEST-LAB",
            },
            headers={"Authorization": f"Bearer {token}"},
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


def test_tariff_environment_defaults_and_request_precedence(client, admin_headers):
    with patch.dict(
        os.environ,
        {"SMARTLAB_TARIFF_PER_KWH": "12.5", "SMARTLAB_TARIFF_CURRENCY": "usd"},
    ):
        payload = {"duration_seconds": 3600.0, "power_watts": 100.0}
        default_response = client.post(
            "/api/v1/analytics/energy/admin-estimate",
            json=payload,
            headers={"Authorization": admin_headers["Authorization"]},
        )
        override_response = client.post(
            "/api/v1/analytics/energy/admin-estimate",
            json={**payload, "tariff_per_kwh": 8.0, "currency": "eur"},
            headers={"Authorization": admin_headers["Authorization"]},
        )

    assert default_response.status_code == 200
    assert default_response.json()["consumption"]["cost"] == pytest.approx(1.25)
    assert default_response.json()["consumption"]["currency"] == "USD"
    assert override_response.status_code == 200
    assert override_response.json()["consumption"]["cost"] == pytest.approx(0.8)
    assert override_response.json()["consumption"]["currency"] == "EUR"


def test_tariff_configuration_rejects_unreasonable_and_invalid_values(client, admin_headers):
    headers = {"Authorization": admin_headers["Authorization"]}
    excessive = client.post(
        "/api/v1/analytics/energy/admin-estimate",
        json={"duration_seconds": 3600.0, "power_watts": 100.0, "tariff_per_kwh": 10001.0},
        headers=headers,
    )
    assert excessive.status_code == 422

    with patch.dict(os.environ, {"SMARTLAB_TARIFF_PER_KWH": "not-a-rate"}):
        invalid_environment = client.post(
            "/api/v1/analytics/energy/admin-estimate",
            json={"duration_seconds": 3600.0, "power_watts": 100.0},
            headers=headers,
        )
    assert invalid_environment.status_code == 422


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
            headers={"Authorization": admin_headers["Authorization"]},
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
            headers={"Authorization": admin_headers["Authorization"]},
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
            headers={"Authorization": admin_headers["Authorization"]},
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


def test_caller_supplied_measured_watts_remain_an_unverified_estimate(client, admin_headers):
    """A request field alone cannot establish that its wattage came from a physical meter."""
    payload = {
        "duration_seconds": 3600.0,
        "measured_power_watts": 85.0,
        "tariff_per_kwh": 8.0,
        "currency": "INR",
    }
    response = client.post("/api/v1/analytics/energy/estimate", json=payload, headers=admin_headers)
    assert response.status_code == 200
    data = response.json()

    assert data["is_calibrated"] is False
    assert "unverified estimate" in data["profile_note"]

    consumption = data["consumption"]
    assert consumption["measurement_type"] == "ESTIMATED"
    assert consumption["power_method"] == "PROFILE_CUSTOM"
    assert consumption["is_calibrated"] is False
    assert consumption["is_energy_measured"] is False
    assert consumption["energy_kwh"] == pytest.approx(0.085, abs=1e-6)
    assert consumption["cost"] == pytest.approx(0.68, abs=1e-6)
    assert data["physically_verified_power_off"] is False


def test_admin_estimator_requires_admin_and_enforces_device_lab_scope(client):
    allowed_lab_id = f"ENERGY-ADMIN-A-{uuid4().hex[:6]}"
    denied_lab_id = f"ENERGY-ADMIN-B-{uuid4().hex[:6]}"
    allowed_device_id = f"PC-ENERGY-ADMIN-A-{uuid4().hex[:6]}"
    denied_device_id = f"PC-ENERGY-ADMIN-B-{uuid4().hex[:6]}"

    with SessionLocal() as db:
        db.add_all([
            Lab(lab_id=allowed_lab_id, name=allowed_lab_id, active=True),
            Lab(lab_id=denied_lab_id, name=denied_lab_id, active=True),
        ])
        db.commit()
        db.add_all([
            Device(
                device_id=allowed_device_id,
                pc_number=allowed_device_id,
                device_name=allowed_device_id,
                lab_name=allowed_lab_id,
                lab_id=allowed_lab_id,
            ),
            Device(
                device_id=denied_device_id,
                pc_number=denied_device_id,
                device_name=denied_device_id,
                lab_name=denied_lab_id,
                lab_id=denied_lab_id,
            ),
        ])
        db.commit()
        _, token = create_admin_session(
            db,
            f"energy-admin-{uuid4().hex[:6]}",
            "LAB_ADMIN",
            [allowed_lab_id],
        )

    url = "/api/v1/analytics/energy/admin-estimate"
    payload = {
        "device_id": allowed_device_id,
        "duration_seconds": 3600.0,
        "power_watts": 100.0,
    }
    assert client.post(url, json=payload).status_code == 401
    assert client.post(
        url,
        json=payload,
        headers={"X-Device-Token": "not-an-admin-session"},
    ).status_code == 401
    assert client.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    ).status_code == 200
    assert client.post(
        url,
        json={**payload, "device_id": denied_device_id},
        headers={"Authorization": f"Bearer {token}"},
    ).status_code == 403


@pytest.mark.parametrize("path", ["/api/v1/analytics/energy/estimate", "/api/v1/energy/estimate"])
def test_device_estimator_routes_require_a_valid_device_token(client, admin_headers, path):
    payload = {"duration_seconds": 3600.0, "power_watts": 100.0}
    assert client.post(path, json=payload).status_code == 401
    assert client.post(path, json=payload, headers={"X-Device-Token": "invalid"}).status_code == 401
    response = client.post(
        path,
        json=payload,
        headers={"X-Device-Token": admin_headers["X-Device-Token"]},
    )
    assert response.status_code == 200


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
