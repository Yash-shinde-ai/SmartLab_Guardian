"""Focused tests for the real local Windows workstation telemetry pipeline.

Validates:
1. Presence-provider interface compatibility.
2. Agent telemetry serialization and schema validation.
3. Backend-client error handling and event buffering.
4. Device registration and telemetry persistence.
5. Honest handling of unavailable sensor data.
"""

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock
import uuid

import httpx
import pytest

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.config import AgentConfig
from agent.app.core.decision import Decision, DecisionEngine, WorkstationContext, WorkstationState
from agent.app.core.identity import DeviceIdentity
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.monitoring.presence import BasePresenceProvider, PresenceProvider, PresenceReading, PresenceState
from agent.app.monitoring.presence_simulator import SimulatedPresenceProvider
from agent.app.monitoring.activity import UserActivityMonitor
from agent.app.monitoring.telemetry import SystemTelemetry, TelemetrySnapshot
from backend.app.schemas.schemas import ActivityCreate, TelemetryCreate


# ---------------------------------------------------------------------------
# 1. Presence-Provider Interface Compatibility
# ---------------------------------------------------------------------------

class CustomSensorProvider(BasePresenceProvider):
    """Custom hardware sensor mock implementing the PresenceProvider protocol."""
    provider_name = "HARDWARE_SENSOR_V1"

    def __init__(self, state: PresenceState = PresenceState.PRESENT):
        self._state = state

    def get_state(self) -> PresenceState:
        return self._state

    def get_confidence(self) -> float | None:
        return 0.95

    def get_timestamp(self) -> datetime:
        return datetime.now(timezone.utc)


def test_presence_provider_interface_conformance():
    """Verify custom and base providers conform to PresenceProvider protocol."""
    provider = CustomSensorProvider(PresenceState.PRESENT)
    
    # Must support get_state, get_confidence, get_timestamp, read_presence
    assert provider.get_state() == PresenceState.PRESENT
    assert provider.get_confidence() == 0.95
    reading = provider.read_presence()
    assert isinstance(reading, PresenceReading)
    assert reading.state == PresenceState.PRESENT
    assert reading.provider_name == "HARDWARE_SENSOR_V1"

    # Base provider defaults
    base = BasePresenceProvider()
    assert base.get_state() == PresenceState.UNKNOWN
    assert base.get_confidence() is None
    assert base.read_presence().state == PresenceState.UNKNOWN


# ---------------------------------------------------------------------------
# 2. Agent Telemetry Serialization
# ---------------------------------------------------------------------------

def test_real_system_telemetry_collection_and_serialization():
    """Verify SystemTelemetry collects real OS metrics and serializes to valid schema."""
    collector = SystemTelemetry()
    snapshot = collector.collect()

    assert isinstance(snapshot, TelemetrySnapshot)
    data = snapshot.as_dict()

    # All expected fields must be present
    required_keys = {
        "collected_at",
        "cpu_percent",
        "memory_percent",
        "disk_percent",
        "bytes_sent",
        "bytes_received",
        "uptime_seconds",
    }
    assert required_keys.issubset(data.keys())

    # Range validations for real workstation metrics
    assert 0.0 <= data["cpu_percent"] <= 100.0
    assert 0.0 <= data["memory_percent"] <= 100.0
    assert 0.0 <= data["disk_percent"] <= 100.0
    assert data["bytes_sent"] >= 0
    assert data["bytes_received"] >= 0
    assert data["uptime_seconds"] >= 0.0

    # Serialization must validate against backend TelemetryCreate schema
    validated = TelemetryCreate(
        event_id=str(uuid.uuid4()),
        device_id="PC-LOCAL-TEST",
        **data,
    )
    assert validated.device_id == "PC-LOCAL-TEST"
    assert validated.cpu_percent == data["cpu_percent"]


# ---------------------------------------------------------------------------
# 3. Backend-Client Error Handling & Conventions
# ---------------------------------------------------------------------------

def test_backend_client_error_handling_and_buffering(tmp_path: Path):
    """Verify BackendClient handles 5xx and connection errors by buffering events."""
    buffer = EventBuffer(tmp_path / "test_buffer.jsonl")

    # Mock server returning 503 Service Unavailable
    mock_transport = httpx.MockTransport(lambda req: httpx.Response(503))
    client = BackendClient("https://backend.mock", buffer, transport=mock_transport)

    telemetry_payload = {
        "device_id": "PC-TEST-01",
        "collected_at": 1000.0,
        "cpu_percent": 15.0,
        "memory_percent": 45.0,
        "disk_percent": 50.0,
        "bytes_sent": 1024,
        "bytes_received": 2048,
        "uptime_seconds": 3600.0,
    }

    # Should not raise exception; should return False and buffer
    assert client.send_telemetry(telemetry_payload) is False
    assert len(buffer.pending()) == 1
    buffered = buffer.pending()[0]
    assert buffered["event_type"] == "telemetry"
    assert buffered["payload"]["device_id"] == "PC-TEST-01"

    # Test send_shutdown_event error handling
    assert client.send_shutdown_event({"device_id": "PC-TEST-01", "status": "WARNING"}) is False
    assert len(buffer.pending()) == 2
    assert buffer.pending()[1]["event_type"] == "shutdown_event"

    client.close()


def test_shutdown_controller_error_resilience():
    """Verify ShutdownController._post_event safely handles client failures."""
    config = AgentConfig(
        device_id="PC-FAIL-TEST",
        pc_number="PC-FAIL-TEST",
        device_name="PC-FAIL-TEST",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("events.jsonl"),
        shutdown_enabled=True,
        shutdown_warning_seconds=10,
        shutdown_execution_enabled=False,
    )

    failing_client = MagicMock()
    failing_client.send_shutdown_event.side_effect = RuntimeError("Network unreachable")

    controller = ShutdownController(config, client=failing_client)
    controller.event_id = "test-event-uuid"
    controller.state = ShutdownState.CANDIDATE

    # Calling _post_event must not raise
    controller._post_event()
    assert failing_client.send_shutdown_event.called


# ---------------------------------------------------------------------------
# 4. Device Registration and Telemetry Persistence
# ---------------------------------------------------------------------------

def test_device_registration_and_telemetry_persistence(tmp_path: Path):
    """Verify device registration and telemetry delivery succeed with real HTTP client conventions."""
    delivered = []

    def mock_backend_handler(request: httpx.Request) -> httpx.Response:
        import json
        payload = json.loads(request.content.decode())
        delivered.append((request.url.path, payload))
        return httpx.Response(202, json={"status": "accepted"})

    transport = httpx.MockTransport(mock_backend_handler)
    client = BackendClient("https://backend.mock", EventBuffer(tmp_path / "buf.jsonl"), transport=transport)

    identity = DeviceIdentity("PC-TEST-REAL", "PC-TEST-REAL", "Test Workstation", "LAB-01")
    assert client.register_device(identity.as_dict()) is True

    telemetry_data = {
        "device_id": identity.device_id,
        "collected_at": 1700000000.0,
        "cpu_percent": 12.5,
        "memory_percent": 64.0,
        "disk_percent": 42.0,
        "bytes_sent": 500000,
        "bytes_received": 1200000,
        "uptime_seconds": 7200.0,
    }
    assert client.send_telemetry(telemetry_data) is True

    assert len(delivered) == 2
    assert delivered[0][0] == "/api/v1/devices/register"
    assert delivered[0][1]["device_id"] == "PC-TEST-REAL"
    assert delivered[1][0] == "/api/v1/telemetry"
    assert delivered[1][1]["cpu_percent"] == 12.5

    client.close()


def test_activity_idle_value_is_preserved_in_http_request(tmp_path: Path):
    delivered = []

    def mock_backend_handler(request: httpx.Request) -> httpx.Response:
        import json
        delivered.append((request.url.path, json.loads(request.content.decode())))
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient(
        "https://backend.mock",
        EventBuffer(tmp_path / "activity_buffer.jsonl"),
        transport=httpx.MockTransport(mock_backend_handler),
    )
    monitor = UserActivityMonitor(
        clock=lambda: 1_700_000_000.0,
        last_input_fn=lambda: (True, 8_000),
        tick_fn=lambda: 131_456,
        session_fn=lambda: (1, 1),
    )
    state = monitor.current_state()
    payload = {
        "device_id": "PC-IDLE-PIPELINE",
        **state.__dict__,
    }

    assert client.send_activity(payload) is True
    assert delivered[0][0] == "/api/v1/activity"
    validated = ActivityCreate(**delivered[0][1])
    assert validated.idle_seconds == 123.456
    client.close()


# ---------------------------------------------------------------------------
# 5. Honest Handling of Unavailable Sensor Data
# ---------------------------------------------------------------------------

def test_honest_handling_of_unavailable_sensor():
    """Verify that unavailable or disabled sensors report UNKNOWN and do not fabricate presence."""
    # When presence simulator is disabled, it must return UNKNOWN
    disabled_sim = SimulatedPresenceProvider(enabled=False)
    assert disabled_sim.get_state() == PresenceState.UNKNOWN
    assert disabled_sim.read_presence().state == PresenceState.UNKNOWN

    # Default BasePresenceProvider must return UNKNOWN
    base_provider = BasePresenceProvider()
    assert base_provider.get_state() == PresenceState.UNKNOWN

    # Decision engine must never interpret UNKNOWN presence as safe to shut down
    from agent.app.core.decision import ScheduleState, WorkloadState
    engine = DecisionEngine(idle_threshold_seconds=1800.0)
    context = WorkstationContext(
        presence=PresenceState.UNKNOWN,
        idle_seconds=2000.0,
        cpu_percent=5.0,
        memory_percent=20.0,
        disk_percent=30.0,
        workload=WorkloadState.NO_SIGNIFICANT_WORKLOAD,
        schedule=ScheduleState.POST_SCHEDULE,
    )
    result = engine.evaluate(context)

    assert "PRESENCE_UNKNOWN" in result.reasons
    assert result.decision == Decision.KEEP_ON
