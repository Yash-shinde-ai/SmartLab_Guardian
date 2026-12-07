from __future__ import annotations

import json
import logging
from pathlib import Path
import time

import httpx
import pytest

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import AgentAuthState, BackendClient
from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig


def _agent_config(tmp_path: Path) -> AgentConfig:
    return AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="Workstation PC-01",
        lab_name="LAB-01",
        backend_url="https://backend.test",
        telemetry_interval=0.5,
        mode_selection_timeout=15.0,
        buffer_max_events=100,
        log_level="INFO",
        buffer_path=tmp_path / "events.jsonl",
        device_token_path=tmp_path / "device.token",
        enrollment_code_path=tmp_path / "enrollment.code",
    )


def _run_cycles(core: AgentCore, max_cycles: int) -> None:
    cycles = {"count": 0}

    def stop_after_n(_timeout=None):
        cycles["count"] += 1
        if cycles["count"] >= max_cycles:
            core.stop_event.set()
        return True

    core.stop_event.wait = stop_after_n  # type: ignore[method-assign]
    core.run()


def test_missing_token_stops_protected_requests_and_preserves_existing_buffer(tmp_path: Path):
    import agent.app.ipc.server as srv_mod

    original_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    try:
        buffer = EventBuffer(tmp_path / "events.jsonl")
        buffer.append("telemetry", {"event_id": "preexisting-ev", "device_id": "PC-01", "cpu_percent": 10.0})
        seen_paths: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_paths.append(request.url.path)
            return httpx.Response(401, json={"detail": "Enrollment authorization required"})

        client = BackendClient(
            "https://backend.test",
            buffer,
            transport=httpx.MockTransport(handler),
            device_token_path=tmp_path / "device.token",
            enrollment_code_path=tmp_path / "enrollment.code",
        )
        core = AgentCore(_agent_config(tmp_path), client=client)
        _run_cycles(core, max_cycles=3)

        # Only one initial registration check; zero protected endpoints or repeated 401 storms.
        assert seen_paths == ["/api/v1/devices/register"]
        assert client.auth_state == AgentAuthState.UNENROLLED
        assert client.is_auth_blocked is True
        # Existing buffer preserved cleanly without adding failed 401 records.
        assert [ev["payload"]["event_id"] for ev in buffer.pending()] == ["preexisting-ev"]
        status = core._ipc_get_status({})
        assert status["enrolled"] is False
        assert status["auth_state"] == "UNENROLLED"
        assert "enrollment" in status["auth_diagnostic"].lower()
    finally:
        srv_mod._HAS_WIN32 = original_win32


def test_revoked_token_halts_request_storm_then_recovers_with_new_enrollment_code(tmp_path: Path, caplog):
    import agent.app.ipc.server as srv_mod

    original_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    caplog.set_level(logging.INFO)
    try:
        buffer = EventBuffer(tmp_path / "events.jsonl")
        token_path = tmp_path / "device.token"
        code_path = tmp_path / "enrollment.code"
        revoked_token = "revoked-secret-token-value-12345"
        new_token = "fresh-secret-token-value-67890"
        fresh_code = "valid-one-time-enrollment-code-" + "x" * 24
        token_path.write_text(revoked_token, encoding="utf-8")

        seen: list[tuple[str, str | None]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            tok = request.headers.get("X-Device-Token")
            seen.append((request.url.path, tok))
            if request.url.path.endswith("/exchange"):
                body = json.loads(request.content.decode("utf-8"))
                assert body["enrollment_code"] == fresh_code
                assert body["lab_name"] == "LAB-01"
                return httpx.Response(200, json={"device_id": "PC-01", "device_token": new_token, "status": "ENROLLING"})
            if request.url.path.endswith("/confirm"):
                if tok == new_token:
                    return httpx.Response(200, json={"device_id": "PC-01", "status": "ACTIVE"})
                return httpx.Response(401, json={"detail": "Invalid device token"})
            if tok == new_token:
                if request.url.path == "/api/v1/device-sessions":
                    return httpx.Response(200, json={"session_id": "sess-1", "status": "active"})
                return httpx.Response(200, json={"status": "ok"})
            return httpx.Response(401, json={"detail": "Invalid device token"})

        client = BackendClient(
            "https://backend.test",
            buffer,
            transport=httpx.MockTransport(handler),
            device_token_path=token_path,
            enrollment_code_path=code_path,
        )
        core = AgentCore(_agent_config(tmp_path), client=client)

        observed_midrun: dict[str, object] = {}
        cycles = {"count": 0}

        def stop_or_provision(_timeout=None):
            cycles["count"] += 1
            if cycles["count"] == 2:
                # Cycles 1-2 must stay halted with zero extra HTTP requests after initial 401.
                observed_midrun["seen_before_code"] = list(seen)
                observed_midrun["auth_state_before_code"] = client.auth_state
                # Admin provisions a fresh one-time enrollment code while agent is running -> auto-recovers.
                code_path.write_text(fresh_code, encoding="utf-8")
            if cycles["count"] >= 3:
                core.stop_event.set()
            return True

        core.stop_event.wait = stop_or_provision  # type: ignore[method-assign]
        core.run()

        # Revoked token stopped after first 401 without flooding heartbeat/telemetry/flush.
        assert observed_midrun["seen_before_code"] == [("/api/v1/workstation-enrollments/PC-01/confirm", revoked_token)]
        assert observed_midrun["auth_state_before_code"] == AgentAuthState.AUTH_FAILED
        assert buffer.pending() == []

        assert client.auth_state == AgentAuthState.AUTHENTICATED
        assert client.has_device_token is True
        assert token_path.read_text(encoding="utf-8") == new_token
        assert not code_path.exists()
        assert any(path == "/api/v1/devices/PC-01/heartbeat" and tok == new_token for path, tok in seen)
        assert any(path == "/api/v1/telemetry" and tok == new_token for path, tok in seen)

        # Agent restart after enrollment must reuse the persisted device token cleanly without re-exchanging.
        restarted_seen_len = len(seen)
        restarted_client = BackendClient(
            "https://backend.test",
            EventBuffer(tmp_path / "events.jsonl"),
            transport=httpx.MockTransport(handler),
            device_token_path=token_path,
            enrollment_code_path=code_path,
        )
        restarted_core = AgentCore(_agent_config(tmp_path), client=restarted_client)
        _run_cycles(restarted_core, max_cycles=1)
        assert restarted_client.auth_state == AgentAuthState.AUTHENTICATED
        assert any(path == "/api/v1/devices/register" and tok == new_token for path, tok in seen[restarted_seen_len:])
        assert not any(path.endswith("/exchange") for path, _ in seen[restarted_seen_len:])
        assert revoked_token not in caplog.text
        assert new_token not in caplog.text
        assert fresh_code not in caplog.text
    finally:
        srv_mod._HAS_WIN32 = original_win32


def test_expired_enrollment_code_is_not_retried_every_cycle(tmp_path: Path, caplog):
    import agent.app.ipc.server as srv_mod

    original_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    try:
        buffer = EventBuffer(tmp_path / "events.jsonl")
        code_path = tmp_path / "enrollment.code"
        expired_code = "expired-one-time-code-" + "y" * 24
        code_path.write_text(expired_code, encoding="utf-8")
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            return httpx.Response(410, json={"detail": "Enrollment code has expired"})

        client = BackendClient(
            "https://backend.test",
            buffer,
            transport=httpx.MockTransport(handler),
            device_token_path=tmp_path / "device.token",
            enrollment_code_path=code_path,
        )
        core = AgentCore(_agent_config(tmp_path), client=client)
        _run_cycles(core, max_cycles=4)

        assert calls == ["/api/v1/workstation-enrollments/PC-01/exchange"]
        assert client.auth_state == AgentAuthState.AUTH_FAILED
        assert code_path.exists()
        assert expired_code not in caplog.text
    finally:
        srv_mod._HAS_WIN32 = original_win32


def test_recoverable_backend_outage_uses_controlled_backoff_and_does_not_drop_buffer(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    buffer.append("telemetry", {"event_id": "buffered-1", "device_id": "PC-01", "cpu_percent": 22.0})
    code_path = tmp_path / "enrollment.code"
    code_path.write_text("recoverable-network-code-" + "k" * 24, encoding="utf-8")
    attempts = {"exchange": 0}
    issued_token = "recovered-device-token"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/exchange"):
            attempts["exchange"] += 1
            if attempts["exchange"] == 1:
                return httpx.Response(503, json={"detail": "Temporary outage"})
            return httpx.Response(200, json={"device_id": "PC-01", "device_token": issued_token, "status": "ENROLLING"})
        if request.url.path.endswith("/confirm"):
            return httpx.Response(200, json={"device_id": "PC-01", "status": "ACTIVE"})
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=tmp_path / "device.token",
        enrollment_code_path=code_path,
        backoff_schedule=(60.0,),
    )
    try:
        payload = {"device_id": "PC-01", "pc_number": "PC-01", "device_name": "PC-01", "lab_name": "LAB-01"}
        assert client.register_device(payload) is False
        assert client.auth_state == AgentAuthState.BACKEND_UNAVAILABLE
        assert client.should_wait_for_backoff() is True
        # Immediate retry within backoff window makes zero HTTP calls.
        assert client.register_device(payload) is False
        assert attempts["exchange"] == 1

        # Once backoff elapses, enrollment succeeds and buffered telemetry can flush.
        client._next_retry_at = time.monotonic() - 1.0
        assert client.register_device(payload) is True
        assert client.auth_state == AgentAuthState.AUTHENTICATED
        assert client.flush(max_attempts=1, base_delay=0) == 1
        assert buffer.pending() == []
    finally:
        client.close()


@pytest.mark.parametrize("failure_mode", ["http_503", "transport"])
def test_transient_heartbeat_failure_updates_auth_state_and_recovers(tmp_path: Path, failure_mode: str):
    token_path = tmp_path / f"{failure_mode}.token"
    token_path.write_text("test-device-token", encoding="utf-8")
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            if failure_mode == "transport":
                raise httpx.ConnectError("Backend unavailable", request=request)
            return httpx.Response(503)
        return httpx.Response(200, json={"status": "active"})

    client = BackendClient(
        "https://backend.test",
        EventBuffer(tmp_path / f"{failure_mode}.jsonl"),
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    try:
        assert client.auth_state == AgentAuthState.AUTHENTICATED
        assert client.send_heartbeat({"device_id": "PC-01"}) is False
        assert client.auth_state == AgentAuthState.BACKEND_UNAVAILABLE
        assert client.has_device_token is True
        assert client.send_heartbeat({"device_id": "PC-01"}) is True
        assert client.auth_state == AgentAuthState.AUTHENTICATED
    finally:
        client.close()


def test_wrong_password_admin_login_401_does_not_lock_out_device_auth(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    token_path = tmp_path / "device.token"
    token_path.write_text("valid-device-token", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/admin/login":
            return httpx.Response(401, json={"detail": "Invalid administrator credentials"})
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
        enrollment_code_path=tmp_path / "enrollment.code",
    )
    try:
        assert client.admin_login({"username": "admin", "password": "wrong", "device_id": "PC-01", "event_id": "e1"}) is None
        assert client.is_auth_blocked is False
        assert client.auth_state == AgentAuthState.AUTHENTICATED
        assert client.send_telemetry({"device_id": "PC-01", "cpu_percent": 10.0}) is True
    finally:
        client.close()


def test_native_admin_logout_uses_bearer_and_verifies_server_response(tmp_path: Path):
    observed: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        return httpx.Response(200, json={"status": "LOGGED_OUT"})

    client = BackendClient(
        "https://backend.test",
        EventBuffer(tmp_path / "events.jsonl"),
        transport=httpx.MockTransport(handler),
        device_token_path=tmp_path / "device.token",
    )
    try:
        assert client.admin_logout("memory-only-session-token") is True
        assert len(observed) == 1
        assert observed[0].method == "POST"
        assert observed[0].url.path == "/api/v1/auth/admin/logout"
        assert observed[0].headers["Authorization"] == "Bearer memory-only-session-token"
        assert observed[0].read() == b"{}"
    finally:
        client.close()


def test_native_admin_logout_failure_is_reported_without_logging_token(
    tmp_path: Path,
    caplog,
):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    client = BackendClient(
        "https://backend.test",
        EventBuffer(tmp_path / "events.jsonl"),
        transport=httpx.MockTransport(handler),
        device_token_path=tmp_path / "device.token",
    )
    try:
        assert client.admin_logout("memory-only-session-token") is False
        assert "HTTP 503" in caplog.text
        assert "memory-only-session-token" not in caplog.text
    finally:
        client.close()


def test_flush_preserves_buffered_events_if_token_revoked_mid_flush(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    buffer.append("telemetry", {"event_id": "ev-1", "device_id": "PC-01", "cpu_percent": 11.0})
    buffer.append("telemetry", {"event_id": "ev-2", "device_id": "PC-01", "cpu_percent": 12.0})
    token_path = tmp_path / "device.token"
    token_path.write_text("revoked-mid-flush", encoding="utf-8")
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(401, json={"detail": "Invalid device token"})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
        enrollment_code_path=tmp_path / "enrollment.code",
    )
    try:
        sent = client.flush(max_attempts=3, base_delay=0)
        assert sent == 0
        # Stops on first 401 instead of retrying 3x per buffered item or deleting events.jsonl.
        assert calls["count"] == 1
        assert client.is_auth_blocked is True
        assert [ev["payload"]["event_id"] for ev in buffer.pending()] == ["ev-1", "ev-2"]
    finally:
        client.close()
