from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig
from agent.app.core.mode import AdminSessionSnapshot, AgentMode, ModeState


class AdminSessionClient:
    auth_state = "AUTHENTICATED"
    auth_diagnostic = "Authenticated."
    is_auth_blocked = False

    def __init__(self, logout_results: list[bool] | None = None) -> None:
        self.logout_results = list(logout_results or [])
        self.logout_tokens: list[str] = []

    def admin_logout(self, access_token: str) -> bool:
        self.logout_tokens.append(access_token)
        return self.logout_results.pop(0) if self.logout_results else True


def _config(tmp_path: Path) -> AgentConfig:
    return AgentConfig(
        device_id="PC-SECURITY-TEST",
        pc_number="PC-SECURITY-TEST",
        device_name="PC-SECURITY-TEST",
        lab_name="LAB-TEST",
        backend_url="https://backend.test",
        telemetry_interval=1,
        mode_selection_timeout=15,
        buffer_max_events=10,
        log_level="INFO",
        buffer_path=tmp_path / "events.jsonl",
    )


def _active_session(expires_at: str | None = None) -> AdminSessionSnapshot:
    return AdminSessionSnapshot(
        admin_session_id="session-test",
        admin_id="admin-test",
        role="LAB_ADMIN",
        device_id="PC-SECURITY-TEST",
        started_at=datetime.now(timezone.utc).isoformat(),
        expires_at=expires_at or (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        status="ACTIVE",
    )


def _files_text(root: Path) -> str:
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in root.rglob("*")
        if path.is_file()
    )


def test_native_session_logout_keeps_token_out_of_ipc_and_persistent_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    client = AdminSessionClient()
    core = AgentCore(_config(tmp_path), client=client)
    access_token = "memory-only-session-token"
    core.mode_manager.authorize_admin(_active_session())
    core._admin_session_token = access_token

    response = core._ipc_logout_admin({})

    assert response["server_revoked"] is True
    assert response["mode_state"] == "ADMIN_LOGGED_OUT"
    assert client.logout_tokens == [access_token]
    assert access_token not in str(response)
    assert access_token not in str(core._ipc_get_admin_session({}))
    assert core._admin_session_token is None
    assert access_token not in _files_text(tmp_path)


def test_failed_native_logout_is_visible_and_can_be_retried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    client = AdminSessionClient([False, True])
    core = AgentCore(_config(tmp_path), client=client)
    access_token = "memory-only-session-token"
    core.mode_manager.authorize_admin(_active_session())
    core._admin_session_token = access_token

    first_response = core._ipc_logout_admin({})
    assert first_response["server_revoked"] is False
    assert first_response["retryable"] is True
    assert core.mode_manager.state is ModeState.ADMIN_LOGGED_OUT
    assert core._admin_session_token == access_token

    second_response = core._ipc_logout_admin({})
    assert second_response["server_revoked"] is True
    assert second_response["retryable"] is False
    assert client.logout_tokens == [access_token, access_token]
    assert core._admin_session_token is None
    assert access_token not in _files_text(tmp_path)


@pytest.mark.parametrize(
    "expires_at",
    [
        (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
        "invalid-expiry",
    ],
)
def test_expired_or_invalid_native_session_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    expires_at: str,
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    core = AgentCore(_config(tmp_path), client=AdminSessionClient())
    core.mode_manager.authorize_admin(_active_session(expires_at))
    core._admin_session_token = "memory-only-session-token"

    response = core._ipc_get_admin_session({})

    assert response["admin_session"] is None
    assert response["mode_state"] == "ADMIN_EXPIRED"
    assert core.mode_manager.agent_mode is AgentMode.STUDENT
    assert core._admin_session_token is None


def test_agent_restart_starts_in_student_mode_without_restoring_admin_token(
    tmp_path: Path,
):
    client = AdminSessionClient()
    first_core = AgentCore(_config(tmp_path), client=client)
    first_core.mode_manager.authorize_admin(_active_session())
    first_core._admin_session_token = "memory-only-session-token"

    restarted_core = AgentCore(_config(tmp_path), client=client)

    assert restarted_core.mode_manager.state is ModeState.USER
    assert restarted_core.mode_manager.agent_mode is AgentMode.STUDENT
    assert restarted_core._admin_session_token is None
