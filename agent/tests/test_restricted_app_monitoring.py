import json
import uuid

import httpx

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.monitoring.applications import RestrictedApplicationMonitor, RunningProcess


def test_restricted_application_match_and_no_match():
    monitor = RestrictedApplicationMonitor()
    monitor.update_policies([
        {"policy_id": "policy-1", "process_name": "game.exe"},
    ])

    assert monitor.collect_violations(
        ["GAME.EXE", "explorer.exe"],
        "DOMAIN\\student",
        student_mode=True,
    ) == [{
        "process_name": "game.exe",
        "policy_id": "policy-1",
        "subject_username": "DOMAIN\\student",
    }]
    assert monitor.collect_violations(
        ["explorer.exe"],
        "DOMAIN\\student",
        student_mode=True,
    ) == []


def test_restricted_application_debounce_and_admin_mode_silence():
    now = {"value": 100.0}
    monitor = RestrictedApplicationMonitor(clock=lambda: now["value"], debounce_seconds=600)
    monitor.update_policies([{"policy_id": "policy-1", "process_name": "game.exe"}])

    assert monitor.collect_violations(["game.exe"], "student", student_mode=False) == []
    first_session = RunningProcess("game.exe", "pid-1")
    second_session = RunningProcess("game.exe", "pid-2")
    assert monitor.collect_violations([first_session], "student", student_mode=True)
    now["value"] += 100
    assert monitor.collect_violations([first_session], "student", student_mode=True) == []
    now["value"] += 499
    assert monitor.collect_violations([second_session], "student", student_mode=True) == []
    now["value"] += 1
    assert monitor.collect_violations([second_session], "student", student_mode=True)


def test_process_session_debounce_survives_agent_restart(tmp_path):
    state_path = tmp_path / "debounce-state.json"
    first = RestrictedApplicationMonitor(clock=lambda: 100.0, state_path=state_path)
    first.update_policies([{"policy_id": "policy-1", "process_name": "game.exe"}])
    assert first.collect_violations(
        [RunningProcess("game.exe", "pid-1")],
        "student",
        student_mode=True,
    )

    restarted = RestrictedApplicationMonitor(clock=lambda: 101.0, state_path=state_path)
    restarted.update_policies([{"policy_id": "policy-1", "process_name": "game.exe"}])
    assert restarted.collect_violations(
        [RunningProcess("game.exe", "pid-1")],
        "student",
        student_mode=True,
    ) == []


def test_cached_policy_and_violation_buffer_replay_after_backend_returns(tmp_path):
    policy_items = [{"policy_id": "policy-1", "process_name": "game.exe"}]
    cache_path = tmp_path / "restricted-applications.json"
    cache_path.write_text(json.dumps(policy_items), encoding="utf-8")
    token_path = tmp_path / "device.token"
    token_path.write_text("test-device-token", encoding="utf-8")
    online = {"value": False}
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append((request.method, request.url.path))
        if not online["value"]:
            raise httpx.ConnectError("backend offline", request=request)
        if request.method == "GET":
            return httpx.Response(200, json={"lab_id": "LAB-01", "items": policy_items})
        return httpx.Response(202, json={"status": "accepted"})

    buffer = EventBuffer(tmp_path / "events.jsonl")
    client = BackendClient(
        "https://backend.test",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    try:
        assert client.fetch_restricted_applications() == policy_items
        payload = {
            "event_id": str(uuid.uuid4()),
            "event_type": "APP_VIOLATION",
            "severity": "WARNING",
            "subject_username": "student",
            "details": {"process_name": "game.exe", "policy_id": "policy-1"},
            "occurred_at": "2026-03-20T12:00:00+00:00",
        }
        assert client.send_security_event(payload) is False
        pending = buffer.pending()
        assert len(pending) == 1
        assert pending[0]["event_type"] == "security_event"
        assert pending[0]["payload"]["event_id"] == payload["event_id"]

        online["value"] = True
        assert client.flush(max_attempts=1) == 1
        assert buffer.pending() == []
        assert paths[-1] == ("POST", "/api/v1/security/events")
    finally:
        client.close()
