import pytest
from datetime import datetime, timezone, timedelta
import uuid

from agent.app.core.config import AgentConfig
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.decision import DecisionResult, Decision, WorkstationState
from agent.app.monitoring.presence import (
    BasePresenceProvider,
    PresenceReading,
    PresenceState,
    PresenceProviderType,
    SensorHealthStatus,
    PresenceValidator,
)
from agent.app.monitoring.presence_simulator import SimulatedPresenceProvider


class MockApprovedHardwareSensor(BasePresenceProvider):
    def __init__(self, state=PresenceState.ABSENT, health=SensorHealthStatus.HEALTHY):
        self.provider_type = PresenceProviderType.CUSTOM_PHYSICAL
        self.is_real_sensor = True
        self.current_state = state
        self.health = health
        self._is_running = True

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def read_presence(self) -> PresenceReading:
        return PresenceReading(
            state=self.current_state,
            confidence=0.99,
            provider_type=self.provider_type,
            is_real_sensor=self.is_real_sensor,
            health_status=self.health,
            timestamp=datetime.now(timezone.utc),
        )

    def is_healthy(self) -> bool:
        return self.health == SensorHealthStatus.HEALTHY

    def get_health_status(self) -> SensorHealthStatus:
        return self.health


# Register the mock sensor for approved tests
PresenceValidator.register_approved_provider_class(MockApprovedHardwareSensor, PresenceProviderType.CUSTOM_PHYSICAL)


class MockWarningDialogProcess:
    """In-memory mock for the external visual shutdown countdown dialog process.
    Prevents popping up topmost desktop Tkinter windows during test execution."""
    def __init__(self, exit_code: int | None = None) -> None:
        self._exit = exit_code

    def poll(self) -> int | None:
        return self._exit

    def terminate(self) -> None:
        self._exit = 0


@pytest.fixture(autouse=True)
def mock_shutdown_warning_dialog(monkeypatch):
    """Replaces real GUI subprocess execution with an in-memory mock process to avoid popping up desktop windows."""
    def _mock_show_dialog(self, seconds: int) -> bool:
        self._warning_proc = MockWarningDialogProcess()
        return True

    monkeypatch.setattr(ShutdownController, "_show_warning_dialog", _mock_show_dialog)


def get_config():
    return AgentConfig(
        device_id="PC-TEST",
        pc_number="PC-TEST",
        device_name="PC-TEST",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=__import__('pathlib').Path("buffer.jsonl"),
        shutdown_enabled=True,
        shutdown_warning_seconds=1,
        shutdown_execution_enabled=False
    )

class MockClient:
    def __init__(self):
        self.events = []
    
    def send_shutdown_event(self, payload):
        self.events.append(payload)
        return True


def test_shutdown_state_machine_simulated():
    config = get_config()
    client = MockClient()
    provider = MockShutdownProvider()
    sensor = MockApprovedHardwareSensor(state=PresenceState.ABSENT)
    controller = ShutdownController(config, client=client, provider=provider, presence_provider=sensor)
    controller.set_latest_presence_reading(sensor.read_presence())
    
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    
    res1 = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        policy_id="pol-123",
        signals={
            "presence": "ABSENT",
            "presence_provider": "CUSTOM_PHYSICAL",
            "idle_seconds": 2400,
            "cpu_percent": 2.0,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
        },
    )
    controller.update(res1)
    
    assert controller.state == ShutdownState.CANDIDATE

    assert controller.event_id is not None
    assert len(client.events) == 1
    
    # 2. Warning / Countdown (next update keeps candidate -> moves to Warning then Countdown)
    controller.update(res1)
    assert controller.state == ShutdownState.COUNTDOWN
    assert len(client.events) == 2
    
    import time
    time.sleep(1.1)
    
    # 3. Final Recheck / Execute
    controller.update(res1)
    assert controller.state == ShutdownState.COMPLETED
    assert len(client.events) >= 3


def test_shutdown_cancellation_on_presence():
    config = get_config()
    client = MockClient()
    controller = ShutdownController(config, client=client, provider=MockShutdownProvider())
    
    res1 = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT",),
        policy_id="pol-1"
    )
    controller.update(res1)
    assert controller.state == ShutdownState.CANDIDATE
    
    # Now presence is detected
    res2 = DecisionResult(
        state=WorkstationState.ACTIVE,
        decision=Decision.KEEP_ON,
        reasons=("PRESENT",),
        policy_id="pol-1"
    )
    controller.update(res2)
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    
    assert any(e["status"] == "CANCELLED" and e["cancellation_reason"] == "SAFETY_CHECK_FAILED" for e in client.events)

def test_shutdown_disabled_in_config():
    config = get_config()
    # explicitly disable
    import dataclasses
    config = dataclasses.replace(config, shutdown_enabled=False)
    
    client = MockClient()
    controller = ShutdownController(config, client=client)
    
    res1 = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT",)
    )
    controller.update(res1)
    assert controller.state == ShutdownState.NOT_ELIGIBLE


def test_shutdown_aborts_if_warning_dialog_fails_to_initialize(monkeypatch):
    config = get_config()
    client = MockClient()
    controller = ShutdownController(config, client=client, provider=MockShutdownProvider())
    
    # Simulate dialog failing to launch (e.g. headless environment or OS error)
    monkeypatch.setattr(controller, "_show_warning_dialog", lambda _sec: False)
    
    res = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
    )
    controller.update(res)  # Moves to CANDIDATE
    controller.update(res)  # Attempts to enter COUNTDOWN, but dialog fails
    
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert any(
        e["status"] == "CANCELLED" and e["cancellation_reason"] == "WARNING_DIALOG_INITIALIZATION_FAILED"
        for e in client.events
    )


def test_shutdown_aborts_if_warning_dialog_closed_early(monkeypatch):
    config = get_config()
    client = MockClient()
    controller = ShutdownController(config, client=client, provider=MockShutdownProvider())
    
    # Mock successful dialog start
    class MockProc:
        def __init__(self):
            self._exit = None
        def poll(self):
            return self._exit
        def terminate(self):
            self._exit = -15
            
    proc = MockProc()
    monkeypatch.setattr(controller, "_show_warning_dialog", lambda _sec: setattr(controller, "_warning_proc", proc) or True)
    
    res = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
    )
    controller.update(res)  # CANDIDATE
    controller.update(res)  # COUNTDOWN
    assert controller.state == ShutdownState.COUNTDOWN
    
    # User clicks 'X' or CANCEL on window -> process terminates with exit code 2 while remaining > 0
    proc._exit = 2
    controller.update(res)  # Should detect early termination and cancel
    
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert any(
        e["status"] == "CANCELLED" and e["cancellation_reason"] == "USER_CANCELLED_OR_WINDOW_CLOSED"
        for e in client.events
    )


def test_windows_shutdown_provider_exact_command_arguments(monkeypatch):
    import inspect
    from agent.app.core.shutdown_provider import WindowsShutdownProvider
    
    # 1. Source code verification: ensure /f is strictly absent and zero timeout is specified
    source = inspect.getsource(WindowsShutdownProvider.request_shutdown)
    assert '["shutdown", "/s", "/t", "0"]' in source
    assert '"/f"' not in source
    assert '"/t", "60"' not in source

    # 2. Runtime invocation verification with mocked subprocess.run
    captured_commands = []

    def mock_subprocess_run(cmd, check=True):
        captured_commands.append(cmd)
        return None

    monkeypatch.setattr("subprocess.run", mock_subprocess_run)
    
    provider = WindowsShutdownProvider()
    result = provider.request_shutdown()
    
    assert result is True
    assert len(captured_commands) == 1
    cmd = captured_commands[0]
    
    # Exact argument assertions: ["shutdown", "/s", "/t", "0"]
    assert cmd == ["shutdown", "/s", "/t", "0"]
    assert "/s" in cmd
    assert "/t" in cmd
    assert "0" in cmd
    assert cmd[cmd.index("/t") + 1] == "0"
    assert "/f" not in cmd


def test_real_provider_remains_disabled_by_default():
    from agent.app.core.config import AgentConfig
    default_config = AgentConfig.from_environment()
    assert default_config.shutdown_enabled is False
    assert default_config.shutdown_execution_enabled is False

    controller = ShutdownController(default_config)
    assert isinstance(controller.provider, MockShutdownProvider)


def test_full_countdown_must_complete_before_provider_invoked():
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=60)
    client = MockClient()
    
    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    controller = ShutdownController(config, client=client, provider=provider)

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "LD2410C_RADAR",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
        },
    )

    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN (warning_seconds=60)
    assert controller.state == ShutdownState.COUNTDOWN
    assert provider.calls == 0

    # Intermediate update during countdown (elapsed < 60s, remaining > 0)
    controller.update(cand)
    assert controller.state == ShutdownState.COUNTDOWN
    assert provider.calls == 0


def test_keyboard_mouse_activity_cancels_countdown():
    config = get_config()
    client = MockClient()
    
    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    controller = ShutdownController(config, client=client, provider=provider)

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
    )
    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    assert controller.state == ShutdownState.COUNTDOWN

    # User activity detected (GetLastInputInfo resets idle time -> ACTIVE / KEEP_ON)
    active = DecisionResult(
        state=WorkstationState.ACTIVE,
        decision=Decision.KEEP_ON,
        reasons=("PRESENT", "USER_INPUT_DETECTED"),
    )
    controller.update(active)

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(e["status"] == "CANCELLED" and e["cancellation_reason"] == "SAFETY_CHECK_FAILED" for e in client.events)


def test_shutdown_cancels_before_command_on_dialog_cancel_or_close(monkeypatch):
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=60)
    client = MockClient()
    
    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    controller = ShutdownController(config, client=client, provider=provider)

    class MockDialogProc:
        def __init__(self, exit_code=None):
            self._exit = exit_code
        def poll(self):
            return self._exit
        def terminate(self):
            self._exit = -15

    # Case A: User clicks CANCEL (dialog exit code 2)
    proc_cancel = MockDialogProc(exit_code=2)
    monkeypatch.setattr(controller, "_show_warning_dialog", lambda _sec: setattr(controller, "_warning_proc", proc_cancel) or True)

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
    )
    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    controller.update(cand)  # Polls dialog

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(e["status"] == "CANCELLED" and e["cancellation_reason"] == "USER_CANCELLED_OR_WINDOW_CLOSED" for e in client.events)

    # Case B: User closes dialog window ('X' button while countdown is active)
    controller_b = ShutdownController(config, client=client, provider=provider)
    proc_close = MockDialogProc(exit_code=0)
    monkeypatch.setattr(controller_b, "_show_warning_dialog", lambda _sec: setattr(controller_b, "_warning_proc", proc_close) or True)
    client.events.clear()

    controller_b.update(cand)  # CANDIDATE
    controller_b.update(cand)  # COUNTDOWN
    assert controller_b.state == ShutdownState.COUNTDOWN
    
    controller_b.update(cand)  # Window closed early
    assert controller_b.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(e["status"] == "CANCELLED" and e["cancellation_reason"] == "USER_CANCELLED_OR_WINDOW_CLOSED" for e in client.events)


def test_final_safety_gate_rejects_unknown_present_stale_missing_simulated_invalid_presence():
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)
    
    invalid_presence_signals = [
        {"presence": "UNKNOWN", "presence_provider": "LD2410C_RADAR"},
        {"presence": "PRESENT", "presence_provider": "LD2410C_RADAR"},
        {"presence": "ABSENT", "presence_provider": "SIMULATED"},
        {"presence": "ABSENT", "presence_provider": "unknown"},
        {"presence": "ABSENT", "presence_provider": ""},
        {"presence": "ABSENT", "presence_provider": None},
    ]

    for signals in invalid_presence_signals:
        client = MockClient()
        class CallTracker(MockShutdownProvider):
            def __init__(self):
                self.calls = 0
            def request_shutdown(self):
                self.calls += 1
                return True
        provider = CallTracker()
        controller = ShutdownController(config, client=client, provider=provider)

        cand = DecisionResult(
            state=WorkstationState.LIKELY_UNUSED,
            decision=Decision.SHUTDOWN_CANDIDATE,
            reasons=("ABSENT", "LONG_IDLE"),
            signals={
                "idle_seconds": 2400,
                "workload": "NO_SIGNIFICANT_WORKLOAD",
                "schedule": "POST_SCHEDULE",
                **signals
            },
        )
        controller.update(cand)  # CANDIDATE
        controller.update(cand)  # COUNTDOWN
        import time
        time.sleep(1.05)
        controller.update(cand)  # Final safety gate evaluation

        assert controller.state == ShutdownState.NOT_ELIGIBLE, f"Failed for signals: {signals}"
        assert provider.calls == 0, f"Provider called unexpectedly for signals: {signals}"
        assert any(e["status"] == "CANCELLED" and "FINAL_SAFETY_GATE_FAILED" in str(e["cancellation_reason"]) for e in client.events)


def test_final_safety_gate_rejects_stale_telemetry_workloads_overrides_schedules():
    import dataclasses
    from datetime import timedelta
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)

    invalid_scenarios = [
        # Stale telemetry timestamp
        {"timestamp": datetime.now(timezone.utc) - timedelta(seconds=120)},
        # Protected or unknown workload
        {"signals": {"workload": "BACKGROUND_WORKLOAD"}},
        {"signals": {"workload": "ACTIVE_WORKLOAD"}},
        {"signals": {"workload": "UNKNOWN_WORKLOAD"}},
        # Active keep-on override
        {"signals": {"override": "KEEP_ON"}},
        # Active schedule
        {"signals": {"schedule": "ACTIVE_SCHEDULE"}},
        {"signals": {"schedule": "SCHEDULE_UNKNOWN"}},
        # Recent user activity
        {"signals": {"idle_seconds": 10}},
    ]

    for scenario in invalid_scenarios:
        client = MockClient()
        class CallTracker(MockShutdownProvider):
            def __init__(self):
                self.calls = 0
            def request_shutdown(self):
                self.calls += 1
                return True
        provider = CallTracker()
        controller = ShutdownController(config, client=client, provider=provider)

        base_signals = {
            "presence": "ABSENT",
            "presence_provider": "LD2410C_RADAR",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        }
        if "signals" in scenario:
            base_signals.update(scenario["signals"])

        ts = scenario.get("timestamp", datetime.now(timezone.utc))

        cand = DecisionResult(
            state=WorkstationState.LIKELY_UNUSED,
            decision=Decision.SHUTDOWN_CANDIDATE,
            reasons=("ABSENT", "LONG_IDLE"),
            signals=base_signals,
            timestamp=ts,
        )
        controller.update(cand)  # CANDIDATE
        controller.update(cand)  # COUNTDOWN
        import time
        time.sleep(1.05)
        controller.update(cand)  # Final safety gate check

        assert controller.state == ShutdownState.NOT_ELIGIBLE, f"Failed for scenario: {scenario}"
        assert provider.calls == 0, f"Provider called unexpectedly for scenario: {scenario}"


def test_final_safety_gate_fails_safely_on_exception(monkeypatch):
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)
    client = MockClient()

    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    controller = ShutdownController(config, client=client, provider=provider)

    # Inject safety gate callback that raises an unexpected exception
    def failing_gate(_decision):
        raise RuntimeError("Unexpected sensor bus I/O failure")

    controller.final_safety_gate = failing_gate

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "LD2410C_RADAR",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
        },
    )
    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    import time
    time.sleep(1.05)
    controller.update(cand)  # Attempts execute, fails safely on gate exception

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(e["status"] == "CANCELLED" and "FINAL_SAFETY_GATE_FAILED" in str(e["cancellation_reason"]) for e in client.events)


def test_final_safety_gate_authorizes_when_all_conditions_satisfied():
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)
    client = MockClient()

    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    sensor = MockApprovedHardwareSensor(state=PresenceState.ABSENT)
    controller = ShutdownController(config, client=client, provider=provider, presence_provider=sensor)
    controller.set_latest_presence_reading(sensor.read_presence())

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "CUSTOM_PHYSICAL",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )
    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    import time
    time.sleep(1.05)
    controller.update(cand)  # Final safety gate passes -> executes

    assert controller.state == ShutdownState.COMPLETED
    assert provider.calls == 1
    assert any(e["status"] == "COMPLETED" for e in client.events)


def test_no_background_thread_can_execute_after_cancellation():
    config = get_config()
    client = MockClient()
    mock_prov = MockShutdownProvider()
    controller = ShutdownController(config, client=client, provider=mock_prov)
    
    res = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT",),
    )
    controller.update(res)  # CANDIDATE
    controller.cancel(reason="USER_INTERACTION")
    
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert controller.event_id is None
    assert controller.countdown_started_at is None


def test_arbitrary_provider_name_string_cannot_authorize_shutdown():
    """An arbitrary string in telemetry signals cannot authorize shutdown without an approved provider instance."""
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)
    client = MockClient()

    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    # No presence_provider attached to controller
    controller = ShutdownController(config, client=client, provider=provider, presence_provider=None)

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "SPOOFED_HARDWARE_RADAR_OR_WEBCAM",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )
    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    import time
    time.sleep(1.05)
    controller.update(cand)  # Final safety gate MUST reject

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(
        e["status"] == "CANCELLED"
        and "NO_PRESENCE_PROVIDER_ATTACHED" in str(e.get("cancellation_reason", ""))
        for e in client.events
    )


def test_simulated_presence_provider_rejected_at_safety_gate():
    """Simulated providers can be used for dev/testing but must NEVER authorize real shutdown."""
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)
    client = MockClient()

    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    sim_sensor = SimulatedPresenceProvider()
    controller = ShutdownController(config, client=client, provider=provider, presence_provider=sim_sensor)
    
    reading = PresenceReading(
        state=PresenceState.ABSENT,
        confidence=1.0,
        provider_type=PresenceProviderType.SIMULATED,
        is_real_sensor=False,
        health_status=SensorHealthStatus.HEALTHY,
        timestamp=datetime.now(timezone.utc),
    )
    controller.set_latest_presence_reading(reading)

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "SimulatedPresenceProvider",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )
    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    import time
    time.sleep(1.05)
    controller.update(cand)  # Final safety gate MUST reject simulated provider

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(
        e["status"] == "CANCELLED"
        and "SIMULATED_PROVIDER" in str(e.get("cancellation_reason", ""))
        for e in client.events
    )


def test_unapproved_physical_provider_class_rejected_at_safety_gate():
    """Even if an object claims is_real_sensor=True, it must be an approved registered class."""
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)
    client = MockClient()

    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()

    class UnapprovedRogueSensor(BasePresenceProvider):
        def __init__(self):
            self.provider_type = PresenceProviderType.CUSTOM_PHYSICAL
            self.is_real_sensor = True
        def start(self): pass
        def stop(self): pass
        def read_presence(self):
            return PresenceReading(
                state=PresenceState.ABSENT,
                provider_type=PresenceProviderType.CUSTOM_PHYSICAL,
                is_real_sensor=True,
                health_status=SensorHealthStatus.HEALTHY,
                timestamp=datetime.now(timezone.utc),
            )
        def is_healthy(self): return True
        def get_health_status(self): return SensorHealthStatus.HEALTHY

    rogue_sensor = UnapprovedRogueSensor()
    controller = ShutdownController(config, client=client, provider=provider, presence_provider=rogue_sensor)
    controller.set_latest_presence_reading(rogue_sensor.read_presence())

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "CUSTOM_PHYSICAL",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )
    controller.update(cand)
    controller.update(cand)
    import time
    time.sleep(1.05)
    controller.update(cand)

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(
        e["status"] == "CANCELLED"
        and "UNAPPROVED_PROVIDER" in str(e.get("cancellation_reason", ""))
        for e in client.events
    )


def test_unhealthy_or_degraded_presence_readings_fail_closed():
    """Readings with camera permission denial, unavailable, failed capture, stale, low quality, or uncertain fail closed to UNKNOWN."""
    degraded_statuses = [
        SensorHealthStatus.PERMISSION_DENIED,
        SensorHealthStatus.UNAVAILABLE,
        SensorHealthStatus.FAILED_FRAME_CAPTURE,
        SensorHealthStatus.STALE_DATA,
        SensorHealthStatus.LOW_QUALITY,
        SensorHealthStatus.UNCERTAIN_DETECTION,
        SensorHealthStatus.DEGRADED,
        SensorHealthStatus.UNKNOWN,
    ]

    sensor = MockApprovedHardwareSensor(state=PresenceState.ABSENT)

    for status in degraded_statuses:
        # 1. PresenceReading post-init must force state to UNKNOWN
        reading = PresenceReading(
            state=PresenceState.ABSENT,  # Intentionally specify ABSENT
            health_status=status,
            provider_type=PresenceProviderType.CUSTOM_PHYSICAL,
            is_real_sensor=True,
            timestamp=datetime.now(timezone.utc),
        )
        assert reading.state == PresenceState.UNKNOWN, f"Status {status} did not force UNKNOWN"

        # 2. PresenceValidator rejects reading
        is_valid, reason = PresenceValidator.validate_provider_authorization(sensor, reading)
        assert not is_valid, f"Status {status} should not be valid for shutdown authorization"


def test_stale_presence_reading_fails_closed():
    """Readings older than 30 seconds are rejected as stale."""
    sensor = MockApprovedHardwareSensor(state=PresenceState.ABSENT)
    
    stale_reading = PresenceReading(
        state=PresenceState.ABSENT,
        health_status=SensorHealthStatus.HEALTHY,
        provider_type=PresenceProviderType.CUSTOM_PHYSICAL,
        is_real_sensor=True,
        timestamp=datetime.now(timezone.utc) - timedelta(seconds=45),
    )
    
    is_valid, reason = PresenceValidator.validate_provider_authorization(sensor, stale_reading)
    assert not is_valid
    assert "STALE_PRESENCE_READING" in reason


def test_simulator_cannot_be_registered_as_approved_physical_sensor():
    """PresenceValidator must raise ValueError if anyone tries to register SimulatedPresenceProvider."""
    with pytest.raises(ValueError, match="Cannot register simulated provider class"):
        PresenceValidator.register_approved_provider_class(SimulatedPresenceProvider, PresenceProviderType.SIMULATED)

    with pytest.raises(ValueError, match="Cannot register simulated provider class"):
        PresenceValidator.register_approved_provider_class(SimulatedPresenceProvider, PresenceProviderType.CUSTOM_PHYSICAL)


def test_approved_provider_registration_alone_does_not_bypass_remaining_safety_checks():
    """Having an approved and healthy sensor reporting ABSENT does NOT bypass workload, schedule, idle, or override checks."""
    import dataclasses
    config = dataclasses.replace(get_config(), shutdown_warning_seconds=1)

    scenarios = [
        ("user_active", {"idle_seconds": 15}),
        ("workload_active", {"workload": "ACTIVE_TRAINING", "cpu_percent": 85.0}),
        ("schedule_active", {"schedule": "WITHIN_SCHEDULE"}),
        ("override_active", {"override": "ADMIN_OVERRIDE_ACTIVE"}),
    ]

    for name, signal_override in scenarios:
        client = MockClient()

        class CallTracker(MockShutdownProvider):
            def __init__(self):
                self.calls = 0
            def request_shutdown(self):
                self.calls += 1
                return True

        provider = CallTracker()
        sensor = MockApprovedHardwareSensor(state=PresenceState.ABSENT)
        controller = ShutdownController(config, client=client, provider=provider, presence_provider=sensor)
        controller.set_latest_presence_reading(sensor.read_presence())

        signals = {
            "presence": "ABSENT",
            "presence_provider": "CUSTOM_PHYSICAL",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        }
        signals.update(signal_override)

        cand = DecisionResult(
            state=WorkstationState.LIKELY_UNUSED,
            decision=Decision.SHUTDOWN_CANDIDATE,
            reasons=("ABSENT", "LONG_IDLE"),
            signals=signals,
        )

        controller.update(cand)  # CANDIDATE
        controller.update(cand)  # COUNTDOWN
        import time
        time.sleep(1.05)
        controller.update(cand)  # Safety gate must evaluate and fail

        assert controller.state == ShutdownState.NOT_ELIGIBLE, f"Scenario {name} should have aborted shutdown"
        assert provider.calls == 0, f"Scenario {name} executed shutdown unexpectedly"
        assert any(e["status"] == "CANCELLED" for e in client.events), f"Scenario {name} did not log cancellation event"




