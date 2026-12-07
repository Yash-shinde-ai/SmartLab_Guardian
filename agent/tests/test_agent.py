from pathlib import Path

import httpx
import pytest

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.config import AgentConfig
from agent.app.core.mode import AgentMode, ModeManager, ModeState, ModeStateMachine, select_mode
from agent.app.core.identity import DeviceIdentity
from agent.app.monitoring.applications import ApplicationSession
from agent.app.monitoring.sessions import ApplicationSessionManager
from agent.app.core.agent_core import AgentCore
from agent.app.core.lifecycle import LifecycleState


def test_identity_is_configured():
    config = AgentConfig("PC-01", "PC-01", "Lab PC", "LAB-01", "http://localhost", 5, 15, 100, "INFO", Path("events"))
    assert DeviceIdentity.from_config(config).as_dict()["device_id"] == "PC-01"


def test_application_sessions_merge_continuous_process():
    manager = ApplicationSessionManager()
    closed, current = manager.observe("python.exe", 10)
    assert closed is None and current.process_name == "python.exe"
    closed, current = manager.observe("python.exe", 11)
    assert closed is None and current.started_at == 10
    closed, current = manager.observe("code.exe", 20)
    assert closed.process_name == "python.exe" and closed.duration_seconds == 10
    assert current.process_name == "code.exe"
    assert manager.observe(None, 30)[0].process_name == "code.exe"


def test_backend_failure_is_buffered(tmp_path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    client = BackendClient("https://backend.invalid", buffer, transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    assert client.send_telemetry({"device_id": "PC-01"}) is False
    assert buffer.pending()[0]["event_type"] == "telemetry"
    client.close()


def test_failed_replay_does_not_duplicate_event(tmp_path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    client = BackendClient("https://backend", buffer, transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    client.send_telemetry({"device_id": "PC-01"})
    client.flush(max_attempts=3, base_delay=0)
    assert len(buffer.pending()) == 1
    client.close()


def test_successful_session_delivery_uses_application_endpoint(tmp_path):
    requests = []
    transport = httpx.MockTransport(lambda request: (requests.append(request), httpx.Response(202))[1])
    client = BackendClient("https://backend", EventBuffer(tmp_path / "events.jsonl"), transport=transport)
    assert client.send_application_session({"device_id": "PC-01", "process_name": "code.exe", "started_at": 10, "ended_at": 20, "duration_seconds": 10})
    assert requests[0].url.path == "/api/v1/application-sessions"
    client.close()


def test_send_heartbeat_delivers_to_heartbeat_endpoint(tmp_path):
    requests = []
    transport = httpx.MockTransport(lambda request: (requests.append(request), httpx.Response(200, json={"status": "active"}))[1])
    client = BackendClient("https://backend", EventBuffer(tmp_path / "events.jsonl"), transport=transport)
    assert client.send_heartbeat({"device_id": "PC-01", "status": "active"}) is True
    assert requests[0].url.path == "/api/v1/devices/PC-01/heartbeat"
    client.close()


def test_heartbeat_failure_does_not_buffer(tmp_path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    client = BackendClient("https://backend.invalid", buffer, transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    assert client.send_heartbeat({"device_id": "PC-01"}) is False
    assert len(buffer.pending()) == 0
    client.close()



def test_buffer_maximum_preserves_oldest_event(tmp_path):
    buffer = EventBuffer(tmp_path / "events.jsonl", max_events=1)
    assert buffer.append("telemetry", {"n": 1})
    assert not buffer.append("telemetry", {"n": 2})
    assert buffer.pending()[0]["payload"] == {"n": 1}


def test_mode_defaults_to_student():
    assert select_mode(None, 15) is AgentMode.STUDENT
    assert select_mode(AgentMode.ADMINISTRATOR, 15) is AgentMode.ADMINISTRATOR


def test_invalid_configuration_fails_clearly():
    config = AgentConfig("", "PC-01", "PC", "LAB", "http://localhost:8000", 5, 15, 10, "INFO", Path("events"))
    try:
        config.validate()
    except ValueError as error:
        assert "device_id" in str(error)
    else:
        raise AssertionError("invalid configuration was accepted")


def test_remote_http_backend_is_rejected_but_loopback_http_is_allowed():
    config = AgentConfig("PC-01", "PC-01", "PC", "LAB", "http://backend.example", 5, 15, 10, "INFO", Path("events"))
    with pytest.raises(ValueError, match="HTTPS except for loopback"):
        config.validate()

    for backend_url in ("http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000", "https://backend.example"):
        allowed = AgentConfig("PC-01", "PC-01", "PC", "LAB", backend_url, 5, 15, 10, "INFO", Path("events"))
        allowed.validate()


def test_typed_content_configuration_is_rejected():
    config = AgentConfig("PC-01", "PC-01", "PC", "LAB", "http://localhost:8000", 5, 15, 10, "INFO", Path("events"), typed_content_enabled=True)
    try:
        config.validate()
    except ValueError as error:
        assert "typed content" in str(error)
    else:
        raise AssertionError("typed content monitoring was enabled")


def test_agent_core_lifecycle_finalizes_resources(tmp_path):
    """AgentCore.start() and stop() must call the expected backend methods.

    The IPC server is started with the socket fallback; we patch _HAS_WIN32
    so the test works without pywin32.  We then verify resource cleanup order.
    """
    import agent.app.ipc.server as srv_mod
    original_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    try:
        class Client:
            def __init__(self):
                self.calls = []
            def register_device(self, payload): self.calls.append("register")
            def start_device_session(self, payload): self.calls.append("start_session")
            def end_device_session(self, session_id, payload): self.calls.append("end_session")
            def flush(self, **kwargs): self.calls.append("flush")
            def close(self): self.calls.append("close")
        config = AgentConfig("PC-01", "PC-01", "PC", "LAB", "http://localhost:8000", 5, 15, 10, "INFO", tmp_path / "events")
        client = Client()
        core = AgentCore(config, client=client)
        core.start()
        assert core.state is LifecycleState.RUNNING
        core.stop()
        assert core.state is LifecycleState.STOPPED
        assert client.calls == ["register", "start_session", "end_session", "flush", "close"]
    finally:
        srv_mod._HAS_WIN32 = original_win32


def test_mode_state_returns_to_non_admin_states():
    states = ModeStateMachine()
    assert states.state is ModeState.USER
    assert states.admin_attempt() is ModeState.ADMIN_PENDING
    assert states.authorize() is ModeState.ADMIN_ACTIVE
    assert states.expire() is ModeState.ADMIN_EXPIRED
    assert states.logout() is ModeState.ADMIN_LOGGED_OUT


def test_mode_manager_imported_correctly():
    """Verify ModeManager is importable and starts in USER state."""
    mgr = ModeManager()
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT
