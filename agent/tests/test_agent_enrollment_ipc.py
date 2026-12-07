from pathlib import Path
from types import SimpleNamespace

from agent.app.core.agent_core import AgentCore
from agent.app.ipc.protocol import IPCError


def _core_for_enrollment(tmp_path: Path, *, has_token: bool = False, auth_blocked: bool = False):
    code_path = tmp_path / "enrollment.code"
    core = AgentCore.__new__(AgentCore)
    core.config = SimpleNamespace(
        enrollment_code_path=code_path,
        buffer_path=tmp_path / "events.jsonl",
    )
    core.client = SimpleNamespace(
        enrollment_code_path=code_path,
        has_device_token=has_token,
        is_auth_blocked=auth_blocked,
    )
    core._device_registered = has_token and not auth_blocked
    return core, code_path


def test_ipc_stores_admin_issued_code_without_returning_it(tmp_path, monkeypatch):
    core, code_path = _core_for_enrollment(tmp_path)
    code = "A" * 43

    def write_secret(path, value):
        Path(path).write_text(value, encoding="utf-8")

    monkeypatch.setattr("agent.app.core.agent_core.write_restricted_secret_file", write_secret)
    response = core._ipc_submit_workstation_enrollment_code({"enrollment_code": code})

    assert response["auth_state"] == "ENROLLING"
    assert code_path.read_text(encoding="utf-8") == code
    assert code not in repr(response)


def test_ipc_rejects_malformed_enrollment_code(tmp_path):
    core, code_path = _core_for_enrollment(tmp_path)

    response = core._ipc_submit_workstation_enrollment_code({"enrollment_code": "not-a-code"})

    assert response["error"] == str(IPCError.MALFORMED_REQUEST)
    assert not code_path.exists()


def test_ipc_does_not_replace_a_healthy_device_credential(tmp_path):
    core, code_path = _core_for_enrollment(tmp_path, has_token=True)

    response = core._ipc_submit_workstation_enrollment_code({"enrollment_code": "A" * 43})

    assert response["error"] == str(IPCError.NOT_AUTHORIZED)
    assert not code_path.exists()


def test_ipc_allows_reenrollment_after_authentication_failure(tmp_path, monkeypatch):
    core, code_path = _core_for_enrollment(tmp_path, has_token=True, auth_blocked=True)
    code = "B" * 43

    def write_secret(path, value):
        Path(path).write_text(value, encoding="utf-8")

    monkeypatch.setattr("agent.app.core.agent_core.write_restricted_secret_file", write_secret)
    response = core._ipc_submit_workstation_enrollment_code({"enrollment_code": code})

    assert response["auth_state"] == "ENROLLING"
    assert code_path.read_text(encoding="utf-8") == code
