from __future__ import annotations

import json
import tkinter as tk
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig
from agent.app.core.decision import Decision, DecisionResult, WorkstationContext, WorkstationState
from agent.app.core.mode import AdminSessionSnapshot, ModeState
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.main import _default_mutex_name
from agent.app.monitoring.presence import (
    BasePresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    PresenceValidator,
    SensorHealthStatus,
)
from agent.ui.app import SmartLabGuardianUI


class _TestPhysicalPresence(BasePresenceProvider):
    def __init__(self) -> None:
        self.provider_type = PresenceProviderType.CUSTOM_PHYSICAL
        self.is_real_sensor = True

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def read_presence(self) -> PresenceReading:
        return PresenceReading(
            state=PresenceState.ABSENT,
            confidence=0.95,
            provider_type=self.provider_type,
            is_real_sensor=True,
            health_status=SensorHealthStatus.HEALTHY,
            timestamp=datetime.now(timezone.utc),
        )

    def is_healthy(self) -> bool:
        return True

    def get_health_status(self) -> SensorHealthStatus:
        return SensorHealthStatus.HEALTHY


PresenceValidator.register_approved_provider_class(_TestPhysicalPresence, PresenceProviderType.CUSTOM_PHYSICAL)


def _agent_config(tmp_path: Path, **overrides) -> AgentConfig:
    defaults = dict(
        device_id="PC-42",
        pc_number="42",
        device_name="Workstation 42",
        lab_name="LAB-42",
        backend_url="https://backend.example",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=100,
        log_level="INFO",
        buffer_path=tmp_path / "events.jsonl",
        shutdown_enabled=True,
        shutdown_warning_seconds=1,
        shutdown_execution_enabled=False,
        enforcement_enabled=True,
    )
    defaults.update(overrides)
    return AgentConfig(**defaults)


def test_shutdown_event_routes_to_agent_endpoint_and_replays_from_buffer(tmp_path: Path):
    token_path = tmp_path / "device.token"
    token_path.write_text("device-secret-token", encoding="utf-8")
    buffer = EventBuffer(tmp_path / "events.jsonl")
    seen_paths: list[str] = []
    online = {"up": False}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if not online["up"]:
            return httpx.Response(503)
        return httpx.Response(202, json={"status": "CANDIDATE"})

    client = BackendClient(
        "https://backend.example",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    try:
        payload = {"event_id": "evt-1", "device_id": "PC-42", "status": "CANDIDATE"}
        assert client.send_shutdown_event(payload) is False
        assert len(buffer.pending()) == 1

        online["up"] = True
        assert client.flush(max_attempts=1, base_delay=0) == 1
        assert seen_paths == ["/api/v1/agent/PC-42/shutdown", "/api/v1/agent/PC-42/shutdown"]
    finally:
        client.close()


def test_service_mode_shutdown_uses_ipc_without_session0_subprocess(tmp_path: Path, monkeypatch):
    import subprocess

    def _forbid_popen(*_args, **_kwargs):
        raise AssertionError("Service mode must never launch UI subprocess inside Session 0")

    monkeypatch.setattr(subprocess, "Popen", _forbid_popen)

    now = {"t": 100.0}
    sensor = _TestPhysicalPresence()
    controller = ShutdownController(
        _agent_config(tmp_path),
        client=None,
        provider=MockShutdownProvider(),
        presence_provider=sensor,
        clock=lambda: now["t"],
        interactive_session=False,
    )
    controller.set_latest_presence_reading(sensor.read_presence())

    # Include naive timestamp to confirm naive/UTC normalization never fails
    naive_now = datetime.now(timezone.utc).replace(tzinfo=None)
    decision = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        policy_id="pol-1",
        policy_version=1,
        timestamp=naive_now,
        signals={
            "presence": "ABSENT",
            "idle_seconds": 600,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "NO_SCHEDULE",
        },
    )

    controller.update(decision)
    assert controller.state == ShutdownState.CANDIDATE

    controller.update(decision)
    assert controller.state == ShutdownState.COUNTDOWN
    snap = controller.status()
    assert snap["event_id"] is not None
    assert snap["warning_visible"] is False

    controller.warning_visible(snap["event_id"])
    assert controller.status()["warning_visible"] is True

    assert controller.cancel("LOCAL_USER_CANCELLED", snap["event_id"]) is True
    assert controller.state == ShutdownState.NOT_ELIGIBLE


def test_ui_i_understand_minimizes_and_shutdown_ipc_popup_cancels():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {"ok": True, "data": {"mode_state": "USER", "enrolled": True, "auth_state": "AUTHENTICATED"}}
        mock_client.request_user_mode.return_value = {"ok": True, "data": {"mode_state": "USER"}}
        mock_client.notifications.return_value = {"ok": True, "data": {"commands": [], "exam_mode": False, "camera_active": False}}
        mock_client.hand_status.return_value = {"ok": True, "data": {"hand": {"status": "NONE"}}}
        mock_client.vision_config.return_value = {"ok": True, "data": {"enabled": False}}
        mock_client.get_shutdown_warning.return_value = {
            "ok": True,
            "data": {"status": "COUNTDOWN", "event_id": "evt-warn-1", "remaining_seconds": 30},
        }
        mock_client.cancel_shutdown.return_value = {"ok": True, "data": {"cancelled": True}}

        ui = SmartLabGuardianUI()
        try:
            ui._select_user()
            buttons = [w for w in ui.root.winfo_children() if isinstance(w, tk.Button)]
            understand_btn = next(b for b in buttons if b.cget("text") == "I UNDERSTAND")
            with patch.object(ui.root, "iconify") as iconify_mock:
                understand_btn.invoke()
            iconify_mock.assert_called_once()
            assert ui.root.winfo_exists() == 1

            mock_client.acknowledge_shutdown_warning.assert_called_with("evt-warn-1")
            assert ui._shutdown_popup is not None
            cancel_btn = next(
                w for w in ui._shutdown_popup.winfo_children()
                if isinstance(w, tk.Button) and w.cget("text") == "CANCEL SHUTDOWN"
            )
            cancel_btn.invoke()
            mock_client.cancel_shutdown.assert_called_once_with("evt-warn-1")
        finally:
            try:
                ui.root.destroy()
            except Exception:
                pass


def test_agent_core_offline_eval_caches_control_and_deduplicates_restrictions(tmp_path: Path):
    import agent.app.ipc.server as srv_mod

    orig_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    try:
        token_path = tmp_path / "device.token"
        token_path.write_text("device-secret-token", encoding="utf-8")
        buffer = EventBuffer(tmp_path / "events.jsonl")
        control_payload = {
            "exam_mode": False,
            "schedule_active": False,
            "keep_on": False,
            "cancelled": False,
            "commands": [],
            "vision": {"enabled": False},
            "restrictions": {"applications": ["steam.exe"], "domains": ["example.com"], "enforce": True},
            "policy": {
                "id": "pol-1",
                "version": 1,
                "idle_threshold_seconds": 600,
                "warning_duration_seconds": 60,
                "minimum_confidence": None,
                "protected_workloads": [],
                "restricted_applications": ["steam.exe"],
                "restricted_domains": ["example.com"],
                "enforce_restrictions": True,
                "shutdown_window_open": False,
            },
        }
        client = BackendClient(
            "https://backend.example",
            buffer,
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=control_payload)),
            device_token_path=token_path,
        )
        assert client.control_snapshot("PC-42", None) is not None
        client.close()

        # Re-open with failing transport -> cached control snapshot is restored for restrictions without shutdown
        offline_client = BackendClient(
            "https://backend.example",
            EventBuffer(tmp_path / "events.jsonl"),
            transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ConnectError("offline", request=req))),
            device_token_path=token_path,
        )
        core = AgentCore(_agent_config(tmp_path), client=offline_client, interactive_session=False)
        try:
            assert core._control_restricted_app_names() == {"steam.exe"}
            offline_eval = core.evaluate_workstation(
                WorkstationContext(presence=PresenceState.ABSENT, idle_seconds=3600, cpu_percent=1.0, online=False, policy_known=False)
            )
            assert offline_eval.decision == Decision.KEEP_ON
            assert offline_eval.state == WorkstationState.OFFLINE

            # In ADMIN_ACTIVE mode, ContentGuard must NOT enforce/report student violations
            seen_events: list[dict] = []
            core.client.send_security_event = lambda payload: seen_events.append(payload) or True
            core.content_guard._list = lambda: [(123, "steam.exe", "admin1")]
            core.content_guard._terminate = lambda _pid: True
            core.session_watcher.poll = lambda: []
            core.mode_manager.authorize_admin(
                AdminSessionSnapshot(
                    admin_session_id="sess-1",
                    admin_id="admin-1",
                    role="SUPER_ADMIN",
                    device_id="PC-42",
                    started_at="2026-01-01T00:00:00Z",
                    expires_at="2099-01-01T00:00:00Z",
                    status="ACTIVE",
                )
            )
            core.check_security()
            assert seen_events == []

            # In USER mode, ContentGuard enforces & reports
            core.mode_manager.reset_to_user()
            core.check_security()
            assert len(seen_events) == 1
            assert seen_events[0]["process_name"] == "steam.exe"
            assert seen_events[0]["action_taken"] == "TERMINATED"
        finally:
            core.stop()
    finally:
        srv_mod._HAS_WIN32 = orig_win32


def test_default_mutex_name_uses_device_id(monkeypatch):
    monkeypatch.setenv("SMARTLAB_DEVICE_ID", "LAB2 PC-09")
    assert _default_mutex_name() == "Local\\SmartLabGuardianAgent_LAB2_PC-09"
