import json
import os
from pathlib import Path

import httpx
import pytest

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.config import AgentConfig
from agent.app.communication.secure_storage import write_restricted_secret_file


def test_agent_exchanges_code_persists_token_and_confirms_before_registration(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    code_path = tmp_path / "enrollment.code"
    token_path = tmp_path / "device.token"
    code_path.write_text("test-enrollment-code-value-" + "x" * 24, encoding="utf-8")
    seen: list[tuple[str, str | None]] = []
    token = "test-only-device-token-value"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("X-Device-Token")))
        if request.url.path.endswith("/exchange"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["enrollment_code"].startswith("test-enrollment-code-value-")
            return httpx.Response(200, json={"device_id": "PC-ENROLL", "device_token": token, "status": "ENROLLING"})
        if request.url.path.endswith("/confirm"):
            return httpx.Response(200, json={"device_id": "PC-ENROLL", "status": "ACTIVE"})
        return httpx.Response(200, json={"device_id": "PC-ENROLL", "token_issued": False})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
        enrollment_code_path=code_path,
    )
    try:
        assert client.register_device({
            "device_id": "PC-ENROLL",
            "pc_number": "PC-ENROLL",
            "device_name": "Enrollment Test",
            "lab_name": "LAB-ENROLL",
        })
        assert [path.rsplit("/", 1)[-1] for path, _ in seen] == ["exchange", "confirm", "register"]
        assert seen[0][1] is None
        assert seen[1][1] == token
        assert seen[2][1] == token
        assert token_path.read_text(encoding="utf-8") == token
        assert not code_path.exists()
        if os.name != "nt":
            assert token_path.stat().st_mode & 0o777 == 0o600
    finally:
        client.close()


def test_agent_restart_reuses_securely_persisted_token_without_replaying_code(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    token_path = tmp_path / "device.token"
    code_path = tmp_path / "enrollment.code"
    token = "persisted-test-device-token"
    token_path.write_text(token, encoding="utf-8")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/confirm"):
            assert request.headers.get("X-Device-Token") == token
        return httpx.Response(200, json={"device_id": "PC-RESTART", "token_issued": False})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
        enrollment_code_path=code_path,
    )
    try:
        assert client.register_device({"device_id": "PC-RESTART", "pc_number": "PC-RESTART", "device_name": "Restart", "lab_name": "LAB"})
        assert seen == [
            "/api/v1/workstation-enrollments/PC-RESTART/confirm",
            "/api/v1/devices/register",
        ]
    finally:
        client.close()


def test_rejected_enrollment_code_is_not_buffered_or_logged_and_remains_for_admin_retry(tmp_path: Path, caplog):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    code_path = tmp_path / "enrollment.code"
    code = "one-time-test-code-" + "z" * 30
    code_path.write_text(code, encoding="utf-8")
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        return httpx.Response(410, json={"detail": "Enrollment code has expired"})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=tmp_path / "device.token",
        enrollment_code_path=code_path,
    )
    try:
        assert not client.register_device({"device_id": "PC-EXPIRED", "pc_number": "PC-EXPIRED", "device_name": "Expired", "lab_name": "LAB"})
        assert seen_paths == ["/api/v1/workstation-enrollments/PC-EXPIRED/exchange"]
        assert code_path.read_text(encoding="utf-8") == code
        assert buffer.pending() == []
        assert code not in caplog.text
    finally:
        client.close()


def test_agent_will_not_send_enrollment_code_over_remote_http(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    code_path = tmp_path / "enrollment.code"
    code_path.write_text("remote-http-test-enrollment-code-value", encoding="utf-8")
    seen: list[httpx.Request] = []
    client = BackendClient(
        "http://backend.example.test",
        buffer,
        transport=httpx.MockTransport(lambda request: (seen.append(request), httpx.Response(200))[1]),
        device_token_path=tmp_path / "device.token",
        enrollment_code_path=code_path,
    )
    try:
        assert not client.register_device({
            "device_id": "PC-HTTP",
            "pc_number": "PC-HTTP",
            "device_name": "HTTP Test",
            "lab_name": "LAB",
        })
        assert seen == []
        assert code_path.exists()
        assert buffer.pending() == []
    finally:
        client.close()


def test_remote_http_never_sends_device_token_and_buffers_telemetry(tmp_path: Path, caplog):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    token_path = tmp_path / "device.token"
    token = "remote-http-device-token-test-value"
    token_path.write_text(token, encoding="utf-8")
    seen: list[httpx.Request] = []
    client = BackendClient(
        "http://backend.example.test",
        buffer,
        transport=httpx.MockTransport(lambda request: (seen.append(request), httpx.Response(200))[1]),
        device_token_path=token_path,
    )
    try:
        assert not client.send_telemetry({"device_id": "PC-HTTP", "cpu_percent": 20})
        assert not client.send_telemetry({"device_id": "PC-HTTP", "cpu_percent": 21})
        assert client._request("POST", "/api/v1/auth/admin/login", {}, "admin_login", buffer_on_failure=False) is None
        assert seen == []
        assert len(buffer.pending()) == 2
        assert token not in caplog.text
    finally:
        client.close()


def test_failed_token_persistence_leaves_agent_unconfirmed_for_admin_retry(tmp_path: Path, monkeypatch):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    code_path = tmp_path / "enrollment.code"
    code_path.write_text("interrupted-enrollment-code-value-" + "x" * 20, encoding="utf-8")
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path.endswith("/exchange"):
            return httpx.Response(
                200,
                json={"device_id": "PC-INTERRUPTED", "device_token": "temporary-token", "status": "ENROLLING"},
            )
        return httpx.Response(200, json={"device_id": "PC-INTERRUPTED"})

    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=tmp_path / "device.token",
        enrollment_code_path=code_path,
    )
    monkeypatch.setattr(client, "_persist_device_token", lambda _token: False)
    try:
        assert not client.register_device({
            "device_id": "PC-INTERRUPTED",
            "pc_number": "PC-INTERRUPTED",
            "device_name": "Interrupted",
            "lab_name": "LAB",
        })
        assert requests == ["/api/v1/workstation-enrollments/PC-INTERRUPTED/exchange"]
        assert code_path.exists()
        assert not (tmp_path / "device.token").exists()
        assert client._device_token is None
    finally:
        client.close()


def test_agent_config_uses_explicit_enrollment_file_paths(monkeypatch, tmp_path: Path):
    buffer_path = tmp_path / "events" / "events.jsonl"
    token_path = tmp_path / "secrets" / "device.token"
    code_path = tmp_path / "secrets" / "enrollment.code"
    monkeypatch.setenv("SMARTLAB_BUFFER_PATH", str(buffer_path))
    monkeypatch.setenv("SMARTLAB_DEVICE_TOKEN_PATH", str(token_path))
    monkeypatch.setenv("SMARTLAB_DEVICE_ENROLLMENT_CODE_PATH", str(code_path))

    config = AgentConfig.from_environment()

    assert config.buffer_path == buffer_path
    assert config.device_token_path == token_path
    assert config.enrollment_code_path == code_path


def test_windows_secret_file_acl_excludes_broad_user_groups(tmp_path: Path):
    if os.name != "nt":
        pytest.skip("Windows ACL verification requires Windows")
    import win32api
    import win32con
    import win32security

    secret_path = tmp_path / "device.token"
    write_restricted_secret_file(secret_path, "acl-test-token")
    process_token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess(),
        win32con.TOKEN_QUERY,
    )
    try:
        current_user_sid = win32security.GetTokenInformation(
            process_token,
            win32security.TokenUser,
        )[0]
    finally:
        win32api.CloseHandle(process_token)

    descriptor = win32security.GetFileSecurity(
        str(secret_path),
        win32security.DACL_SECURITY_INFORMATION,
    )
    dacl = descriptor.GetSecurityDescriptorDacl()
    allowed_sids = {
        win32security.ConvertSidToStringSid(dacl.GetAce(index)[2])
        for index in range(dacl.GetAceCount())
        if dacl.GetAce(index)[0][0] == win32security.ACCESS_ALLOWED_ACE_TYPE
    }
    expected_sids = {
        win32security.ConvertSidToStringSid(current_user_sid),
        win32security.ConvertSidToStringSid(
            win32security.CreateWellKnownSid(win32security.WinLocalSystemSid, None)
        ),
        win32security.ConvertSidToStringSid(
            win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
        ),
    }
    forbidden_sids = {
        win32security.ConvertSidToStringSid(
            win32security.CreateWellKnownSid(win32security.WinWorldSid, None)
        ),
        win32security.ConvertSidToStringSid(
            win32security.CreateWellKnownSid(win32security.WinBuiltinUsersSid, None)
        ),
        win32security.ConvertSidToStringSid(
            win32security.CreateWellKnownSid(win32security.WinAuthenticatedUserSid, None)
        ),
    }
    assert allowed_sids == expected_sids
    assert allowed_sids.isdisjoint(forbidden_sids)
