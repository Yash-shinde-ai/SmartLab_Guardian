from __future__ import annotations

import json
from pathlib import Path

from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig
from agent.app.core.mode import AgentMode, ModeState
from agent.ui.startup_logging import log_startup_event


class CancellationClient:
    def __init__(self) -> None:
        self.cancelled_event_ids: list[str] = []

    def cancel_admin_access_attempt(self, event_id: str) -> bool:
        self.cancelled_event_ids.append(event_id)
        return True


def _config(tmp_path: Path) -> AgentConfig:
    return AgentConfig(
        device_id="PC-TEST",
        pc_number="PC-TEST",
        device_name="PC-TEST",
        lab_name="LAB-TEST",
        backend_url="https://backend.test",
        telemetry_interval=1,
        mode_selection_timeout=15,
        buffer_max_events=10,
        log_level="INFO",
        buffer_path=tmp_path / "events.jsonl",
        admin_access_attempt_ttl_seconds=300,
    )


def test_agent_timeout_returns_to_student_and_requests_backend_cancellation(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    client = CancellationClient()
    core = AgentCore(_config(tmp_path), client=client)
    core.mode_manager.begin_admin_attempt("evt-timeout", now_monotonic=10.0)
    core.ipc_server.register_pending_event("evt-timeout")

    assert core._expire_pending_admin_attempt(now_monotonic=309.0) is False
    assert core.mode_manager.state is ModeState.ADMIN_PENDING

    assert core._expire_pending_admin_attempt(now_monotonic=310.0) is True
    assert client.cancelled_event_ids == ["evt-timeout"]
    assert core.mode_manager.state is ModeState.USER
    assert core.mode_manager.agent_mode is AgentMode.STUDENT
    assert core.ipc_server.consume_pending_event("evt-timeout") is False
    assert "evt-timeout" not in str(core._ipc_get_status({}))


def test_student_request_and_go_back_cancel_the_agent_owned_event(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    client = CancellationClient()
    core = AgentCore(_config(tmp_path), client=client)

    core.mode_manager.begin_admin_attempt("evt-student")
    core.ipc_server.register_pending_event("evt-student")
    assert core._ipc_request_user_mode({})["mode_state"] == "USER"
    assert core.ipc_server.consume_pending_event("evt-student") is False

    core.mode_manager.begin_admin_attempt("evt-go-back")
    core.ipc_server.register_pending_event("evt-go-back")
    result = core._ipc_cancel_admin_mode({"event_id": "evt-go-back"})

    assert result == {"mode_state": "USER", "status": "CANCELLED"}
    assert client.cancelled_event_ids == ["evt-student", "evt-go-back"]
    assert core.ipc_server.consume_pending_event("evt-go-back") is False


def test_startup_mode_log_records_ui_and_transitions_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    log_startup_event("ui_started")
    log_startup_event(
        "mode_transition",
        previous_state="ADMIN_PENDING",
        current_state="USER",
        reason="admin_attempt_timeout",
    )
    log_startup_event("ui_exit", reason="window_close")

    log_path = tmp_path / "SmartLabGuardian" / "logs" / "startup-mode.log"
    records = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert [record["event"] for record in records] == ["ui_started", "mode_transition", "ui_exit"]
    assert records[1]["previous_state"] == "ADMIN_PENDING"
    assert records[1]["current_state"] == "USER"
    assert records[2]["reason"] == "window_close"
    assert all(not {"token", "password", "code"}.intersection(record) for record in records)
