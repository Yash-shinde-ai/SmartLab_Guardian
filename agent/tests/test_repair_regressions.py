"""Targeted regression tests for agent shutdown, command relay, vision, and startup policy sync fixes."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading

import httpx

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.agent_core import AgentCore
from agent.app.core.commands import CommandRelay
from agent.app.core.config import AgentConfig
from agent.app.core.decision import Decision, DecisionResult, WorkstationState
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.monitoring.presence import (
    BasePresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    SensorHealthStatus,
)
from agent.app.monitoring.vision import Observation, VisionMonitor


def _make_config(tmp_path: Path, **overrides) -> AgentConfig:
    defaults = {
        "device_id": "PC-REG-01",
        "pc_number": "PC-REG-01",
        "device_name": "Workstation REG-01",
        "lab_name": "LAB-REG",
        "backend_url": "http://localhost:8000",
        "telemetry_interval": 5.0,
        "mode_selection_timeout": 15.0,
        "buffer_max_events": 1000,
        "log_level": "INFO",
        "buffer_path": tmp_path / "events.jsonl",
        "shutdown_enabled": True,
        "shutdown_warning_seconds": 10,
        "shutdown_execution_enabled": False,
    }
    defaults.update(overrides)
    return AgentConfig(**defaults)


def test_shutdown_409_never_buffers_or_wedges_newer_events(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "buf.jsonl", max_events=100)
    token_path = tmp_path / "token.txt"
    token_path.write_text("x" * 40, encoding="utf-8")

    # Pre-seed an older conflicting shutdown event in the buffer alongside a valid telemetry event
    assert buffer.append(
        "shutdown_event",
        {"event_id": "evt-old", "device_id": "PC-REG-01", "status": "EXECUTING"},
    )
    assert buffer.append(
        "telemetry",
        {"event_id": "tel-1", "device_id": "PC-REG-01", "cpu_percent": 12.0},
    )

    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path.endswith("/shutdown"):
            return httpx.Response(409, json={"detail": "Cancelled by admin"})
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient(
        "http://localhost:8000",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    try:
        # Direct 409 on send_shutdown_event must not re-append into EventBuffer
        assert (
            client.send_shutdown_event(
                {"event_id": "evt-live", "device_id": "PC-REG-01", "status": "CANCELLED"}
            )
            is False
        )
        assert len(buffer.pending()) == 2

        # Flush must discard the unrecoverable 409 shutdown event and still deliver telemetry
        flushed = client.flush(max_attempts=1, base_delay=0)
        assert flushed == 1
        assert buffer.pending() == []
        assert "/api/v1/telemetry" in seen_paths
    finally:
        client.close()


def test_shutdown_controller_aborts_execution_on_backend_409(tmp_path: Path, monkeypatch):
    buffer = EventBuffer(tmp_path / "buf.jsonl", max_events=100)
    token_path = tmp_path / "token.txt"
    token_path.write_text("x" * 40, encoding="utf-8")

    class _TrackerProvider(MockShutdownProvider):
        def __init__(self) -> None:
            self.calls = 0

        def request_shutdown(self) -> bool:
            self.calls += 1
            return True

    class _Sensor(BasePresenceProvider):
        provider_type = PresenceProviderType.CUSTOM_PHYSICAL
        is_real_sensor = True

        def is_healthy(self) -> bool:
            return True

        def get_health_status(self) -> SensorHealthStatus:
            return SensorHealthStatus.HEALTHY

        def read_presence(self) -> PresenceReading:
            return PresenceReading(
                state=PresenceState.ABSENT,
                timestamp=datetime.now(timezone.utc),
                confidence=0.95,
                provider_name="CUSTOM_PHYSICAL",
                provider_type=PresenceProviderType.CUSTOM_PHYSICAL,
                health_status=SensorHealthStatus.HEALTHY,
                is_real_sensor=True,
            )

    from agent.app.monitoring.presence import PresenceValidator

    PresenceValidator.register_approved_provider_class(_Sensor, PresenceProviderType.CUSTOM_PHYSICAL)
    clock_now = {"t": 100.0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read().decode("utf-8")
        if '"EXECUTING"' in body:
            return httpx.Response(409, json={"detail": "Admin cancelled"})
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient(
        "http://localhost:8000",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    provider = _TrackerProvider()
    controller = ShutdownController(
        _make_config(tmp_path, shutdown_warning_seconds=10),
        client=client,
        provider=provider,
        presence_provider=_Sensor(),
        clock=lambda: clock_now["t"],
        interactive_session=False,
    )
    controller.set_latest_presence_reading(_Sensor().read_presence())
    decision = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        policy_id="pol-1",
        policy_version=1,
        timestamp=datetime.now(timezone.utc),
        signals={
            "presence": "ABSENT",
            "idle_seconds": 900,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "NO_SCHEDULE",
        },
    )
    try:
        controller.update(decision)
        assert controller.state == ShutdownState.CANDIDATE
        controller.update(decision)
        assert controller.state == ShutdownState.COUNTDOWN

        clock_now["t"] += 11.0
        controller.update(decision)
        assert provider.calls == 0
        assert controller.state == ShutdownState.NOT_ELIGIBLE
    finally:
        client.close()
        PresenceValidator.unregister_approved_provider_class(_Sensor)


def test_command_relay_retries_failed_reports_and_client_buffers_command_result(tmp_path: Path):
    fail_once = {"fail": True}
    delivered: list[tuple[str, str, str]] = []

    def report(command_id: str, status: str, result: str) -> bool:
        if fail_once["fail"]:
            return False
        delivered.append((command_id, status, result))
        return True

    relay = CommandRelay(report=report, direct=True, message=lambda _msg: True)
    relay.receive([{"command_id": "cmd-1", "kind": "MESSAGE", "message": "Save files"}])
    assert delivered == []

    fail_once["fail"] = False
    relay.receive([])
    assert delivered == [("cmd-1", "COMPLETED", "Shown on screen")]

    # BackendClient.command_result buffers on 503 and flushes cleanly without device_id/command_id extras
    buffer = EventBuffer(tmp_path / "cmd_buf.jsonl", max_events=50)
    token_path = tmp_path / "cmd_token.txt"
    token_path.write_text("y" * 40, encoding="utf-8")
    online = {"up": False}
    bodies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.read().decode("utf-8"))
        if not online["up"]:
            return httpx.Response(503)
        return httpx.Response(202, json={"status": "COMPLETED"})

    client = BackendClient(
        "http://localhost:8000",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    try:
        assert client.command_result("PC-REG-01", "cmd-2", "COMPLETED", "Done") is False
        assert len(buffer.pending()) == 1
        online["up"] = True
        assert client.flush(max_attempts=1, base_delay=0) == 1
        assert buffer.pending() == []
        assert '"command_id"' not in bodies[-1]
        assert json.loads(bodies[-1]) == {"status": "COMPLETED", "result": "Done"}
    finally:
        client.close()


def test_vision_monitor_read_presence_emits_webcam_real_sensor_metadata():
    monitor = VisionMonitor(locally_enabled=True)
    unavailable = monitor.read_presence()
    assert unavailable.provider_type == PresenceProviderType.WEBCAM
    assert unavailable.is_real_sensor is True
    assert unavailable.health_status == SensorHealthStatus.UNAVAILABLE
    assert unavailable.state == PresenceState.UNKNOWN

    with monitor._lock:
        monitor._latest = Observation(
            observed_at=datetime.now(timezone.utc),
            camera_status="ACTIVE",
            person_present=False,
            people_count=0,
            confidence=0.92,
            model="test-detector",
        )
        monitor._latest_at = monitor._clock()

    reading = monitor.read_presence()
    assert reading.provider_type == PresenceProviderType.WEBCAM
    assert reading.is_real_sensor is True
    assert reading.health_status == SensorHealthStatus.HEALTHY
    assert reading.state == PresenceState.ABSENT
    assert reading.confidence == 0.92


def test_agent_core_fetches_restricted_apps_immediately_after_boot(tmp_path: Path, monkeypatch):
    cfg = _make_config(
        tmp_path,
        application_monitor_enabled=True,
        web_monitor_enabled=False,
    )
    fetched = {"count": 0}

    class _FakeClient:
        has_device_token = True
        is_auth_blocked = False
        auth_state = "AUTHENTICATED"
        auth_diagnostic = "ok"
        session_confirmed = True
        restricted_applications_debounce_path = None
        buffer = None

        def register_device(self, *_a, **_kw):
            return True

        def start_device_session(self, *_a, **_kw):
            return True

        def end_device_session(self, *_a, **_kw):
            return True

        def flush(self, *_a, **_kw):
            return 0

        def close(self):
            return None

        def send_heartbeat(self, *_a, **_kw):
            return True

        def send_telemetry(self, *_a, **_kw):
            return True

        def send_activity(self, *_a, **_kw):
            return True

        def control_snapshot(self, *_a, **_kw):
            return None

        def fetch_restricted_applications(self):
            fetched["count"] += 1
            return []

        def send_security_event(self, *_a, **_kw):
            return True

    # Simulate OS monotonic clock < 300s after boot
    monkeypatch.setattr("agent.app.core.agent_core.time.monotonic", lambda: 15.0)
    core = AgentCore(cfg, client=_FakeClient())
    core.stop_event = threading.Event()

    def _stop_after_wait(_timeout):
        core.stop_event.set()
        return True

    core.stop_event.wait = _stop_after_wait
    core.run()
    assert fetched["count"] == 1
