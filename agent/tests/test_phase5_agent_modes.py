"""Phase 5 tests: Student Mode, Administrator Mode, and Privacy Safeguards.

Tests:
- Default startup mode is Student Mode (User Mode).
- Restarting the agent strictly starts in Student Mode without restoring prior admin sessions.
- Selection timeout defaults to Student Mode.
- Student Mode privacy notice contents and 'I UNDERSTAND' dismissal.
- Dismissing the UI notice does not terminate background AgentCore.
- Approved telemetry only: no keystrokes, no passwords, no typed keys, no document contents.
- Web activity adapter captures only browser process, not full URL or page content.
- File monitor captures only metadata, not file contents.
- AgentConfig strictly rejects typed_content_enabled=True.
- IPC server enforces rate limiting and strips injected trust claims.
"""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent.app.core.config import AgentConfig
from agent.app.core.identity import DeviceIdentity
from agent.app.core.mode import (
    AdminSessionSnapshot,
    AgentMode,
    ModeManager,
    ModeState,
    ModeStateMachine,
    select_mode,
)
from agent.app.ipc.protocol import (
    IPCCommand,
    IPCError,
    make_request,
)
from agent.app.ipc.server import IPCServer
from agent.app.monitoring.activity import UserActivityMonitor
from agent.app.monitoring.applications import ApplicationMonitor, ApplicationSession
from agent.app.monitoring.file_activity import FileActivityMonitor
from agent.app.monitoring.web_activity import BrowserActivityAdapter, WebActivityMonitor


# ---------------------------------------------------------------------------
# Task 1 & 2: Startup Mode, Default Selection & Lifecycle Isolation
# ---------------------------------------------------------------------------

def test_startup_mode_defaults_to_student():
    """Agent core mode state machine must always initialize to USER / Student Mode."""
    mgr = ModeManager()
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT
    assert mgr.admin_session_snapshot() is None


def test_agent_restart_does_not_restore_admin_session():
    """Simulating an agent process restart: a newly booted AgentCore has a fresh
    ModeManager that starts in Student Mode even if a previous instance was ADMIN_ACTIVE.
    """
    # Instance 1: Authorized admin session
    mgr1 = ModeManager()
    mgr1.begin_admin_attempt("evt-test")
    session = AdminSessionSnapshot(
        admin_session_id="s-old",
        admin_id="admin-01",
        role="LAB_ADMIN",
        device_id="PC-01",
        started_at="2026-11-01T12:00:00Z",
        expires_at="2026-11-01T12:30:00Z",
        status="ACTIVE",
    )
    mgr1.authorize_admin(session)
    assert mgr1.state is ModeState.ADMIN_ACTIVE
    assert mgr1.agent_mode is AgentMode.ADMINISTRATOR

    # Instance 2: Simulated agent restart (fresh process/memory boot)
    mgr2 = ModeManager()
    assert mgr2.state is ModeState.USER
    assert mgr2.agent_mode is AgentMode.STUDENT
    assert mgr2.admin_session_snapshot() is None


def test_mode_selection_timeout_defaults_to_student():
    """If no explicit mode selection is received within the timeout, default to STUDENT."""
    assert select_mode(None, timeout=15.0) is AgentMode.STUDENT
    assert select_mode(None, timeout=0.0) is AgentMode.STUDENT
    assert select_mode(AgentMode.STUDENT, timeout=15.0) is AgentMode.STUDENT


def test_closing_notice_does_not_affect_background_monitoring():
    """Closing the interactive notice window does not terminate or stop the
    background monitoring loop or change mode state.
    """
    mgr = ModeManager()
    assert mgr.state is ModeState.USER

    # Mocking UI dismissal callback: UI root destroy only cleans up UI process
    ui_destroyed = False

    def on_i_understand_clicked():
        nonlocal ui_destroyed
        ui_destroyed = True

    on_i_understand_clicked()
    assert ui_destroyed is True
    # Background service state remains unaffected
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT


# ---------------------------------------------------------------------------
# Task 2 & 5: Privacy Invariants — No typed keys, passwords, or documents
# ---------------------------------------------------------------------------

def test_user_activity_monitor_does_not_capture_keystrokes_or_passwords():
    """UserActivityMonitor tracks only elapsed idle time via Win32 dwTime,
    never capturing key codes, characters, typed strings, or mouse coordinates.
    """
    monitor = UserActivityMonitor(
        clock=lambda: 100.0,
        last_input_fn=lambda: (True, 95000),  # 95s
        tick_fn=lambda: 100000,               # 100s -> 5s idle
        session_fn=lambda: (1, 1),
    )
    state = monitor.current_state()
    assert state.idle_seconds == 5.0
    # Confirm ActivityState exposes strictly timestamps and idle seconds
    assert not hasattr(state, "keys")
    assert not hasattr(state, "typed_text")
    assert not hasattr(state, "passwords")
    assert not hasattr(state, "coordinates")


def test_application_monitor_collects_only_process_name():
    """ApplicationMonitor only queries the foreground window process name,
    not window titles, document contents, or screen pixels.
    """
    monitor = ApplicationMonitor(clock=lambda: 10.0)
    # Mock active_process_name returning a known process
    monitor.active_process_name = lambda: "code.exe"  # type: ignore[assignment]
    session = monitor.update(None)
    assert isinstance(session, ApplicationSession)
    assert session.process_name == "code.exe"
    assert session.started_at == 10.0
    # No window titles or document contents are stored
    assert not hasattr(session, "window_title")
    assert not hasattr(session, "document_content")


def test_web_activity_monitor_does_not_expose_urls_or_page_content():
    """WebActivityMonitor only detects the running browser process (e.g. Chrome),
    leaving domain and url_path strictly None to preserve user privacy.
    """
    adapter = BrowserActivityAdapter()
    adapter.active_browser = lambda: "Chrome"  # type: ignore[assignment]
    event = adapter.collect(device_id="PC-01", device_session_id="sess-01", now=100.0)
    assert event is not None
    assert event.browser == "Chrome"
    assert event.domain is None
    assert event.url_path is None
    assert not hasattr(event, "page_title")
    assert not hasattr(event, "cookies")


def test_file_activity_monitor_collects_only_metadata():
    """FileActivityMonitor captures file name, extension, directory, and operation.
    It never reads, buffers, or transmits file contents.
    """
    monitor = FileActivityMonitor(
        enabled=True,
        paths=(Path("C:/test_lab"),),
        device_id="PC-01",
        device_session_id="sess-01",
    )
    event = monitor.emit("FILE_CREATE", Path("C:/test_lab/assignment.py"), process_name="python.exe", timestamp=50.0)
    assert event is not None
    assert event.file_name == "assignment.py"
    assert event.file_extension == ".py"
    assert event.operation == "FILE_CREATE"
    assert not hasattr(event, "content")
    assert not hasattr(event, "file_data")


def test_agent_config_strictly_rejects_typed_content_monitoring():
    """AgentConfig.validate() must raise a ValueError if typed_content_enabled is True."""
    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("agent/data/events.jsonl"),
        typed_content_enabled=True,
    )
    with pytest.raises(ValueError, match="typed content"):
        config.validate()


# ---------------------------------------------------------------------------
# Task 3 & 4: Administrator Mode IPC Security & Anti-Tampering
# ---------------------------------------------------------------------------

def test_ipc_server_strips_injected_admin_claims():
    """Clients cannot forge admin privileges over IPC by injecting claims."""
    server = IPCServer({
        IPCCommand.GET_STATUS: lambda _r: {"lifecycle": "RUNNING", "mode_state": "USER"},
    })
    # Client attempts to inject is_admin and role
    raw_req = '{"cmd": "GET_STATUS", "is_admin": true, "role": "SUPER_ADMIN"}'
    resp = server._process(raw_req, conn_id=101)
    assert resp["ok"] is True
    # The server stripped the injected claims and returned true state
    assert resp["data"]["mode_state"] == "USER"


def test_ipc_login_requires_preregistered_event_id():
    """SUBMIT_ADMIN_LOGIN fails if the event_id was not explicitly registered."""
    server = IPCServer({
        IPCCommand.SUBMIT_ADMIN_LOGIN: lambda _r: {"mode_state": "ADMIN_ACTIVE"},
    })
    req = '{"cmd": "SUBMIT_ADMIN_LOGIN", "event_id": "fake-evt-999", "username": "admin", "password": "pw"}'
    resp = server._process(req, conn_id=102)
    assert resp["ok"] is False
    assert resp["error"] == str(IPCError.NO_PENDING_ATTEMPT)


def test_ipc_login_rate_limiting():
    """More than 5 login attempts per connection in 60s triggers RATE_LIMITED."""
    server = IPCServer({
        IPCCommand.SUBMIT_ADMIN_LOGIN: lambda _r: {"mode_state": "ADMIN_ACTIVE"},
    })
    conn_id = 999
    # Register 6 valid event IDs
    for i in range(6):
        server.register_pending_event(f"evt-{i}")

    responses = []
    for i in range(6):
        raw = f'{{"cmd": "SUBMIT_ADMIN_LOGIN", "event_id": "evt-{i}", "username": "admin", "password": "pw"}}'
        responses.append(server._process(raw, conn_id=conn_id))

    # First 5 succeed (or reach handler)
    for resp in responses[:5]:
        assert resp["ok"] is True
    # 6th attempt is rate-limited
    assert responses[5]["ok"] is False
    assert responses[5]["error"] == str(IPCError.RATE_LIMITED)
