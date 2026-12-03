"""Regression tests for agent session confirmation, buffer replay, and heartbeat independence."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig


def test_start_device_session_returns_none_on_backend_failure(tmp_path: Path):
    """BackendClient must never fabricate or assume a session ID exists when creation fails."""
    buffer = EventBuffer(tmp_path / "events.jsonl")
    transport = httpx.MockTransport(lambda req: httpx.Response(503))
    client = BackendClient("http://backend.invalid", buffer, transport=transport)

    result = client.start_device_session({
        "session_id": "11111111-1111-1111-1111-111111111111",
        "device_id": "PC-01",
        "mode": "USER / STUDENT MODE",
    })
    assert result is None
    assert len(buffer.pending()) == 1
    assert buffer.pending()[0]["event_type"] == "device_session_start"
    client.close()


def test_flush_drops_permanent_422_and_delivers_subsequent_telemetry(tmp_path: Path):
    """A permanent 422 poison event in the buffer must not block newer valid events."""
    buffer = EventBuffer(tmp_path / "events.jsonl")
    buffer.append("telemetry", {"event_id": "bad-ev", "device_id": "PC-01", "cpu_percent": 999})
    buffer.append("telemetry", {"event_id": "good-ev", "device_id": "PC-01", "cpu_percent": 15.0})

    seen_ids: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_ids.append(body["event_id"])
        if body["event_id"] == "bad-ev":
            return httpx.Response(422, json={"detail": "validation error"})
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient("http://backend", buffer, transport=httpx.MockTransport(handler))
    sent = client.flush(max_attempts=1, base_delay=0)

    assert sent == 1
    assert seen_ids == ["bad-ev", "good-ev"]
    assert buffer.pending() == []
    client.close()


def test_agent_core_omits_unconfirmed_session_and_keeps_heartbeat_running(tmp_path: Path):
    """If device session creation fails and telemetry returns 500, AgentCore must:
    1. Keep sending heartbeats independently.
    2. Never send an unconfirmed device_session_id on decisions.
    3. Retry session confirmation and attach device_session_id once confirmed.
    """
    import agent.app.ipc.server as srv_mod

    original_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    try:
        session_calls = {"count": 0}
        heartbeats: list[str] = []
        decision_sessions: list[str | None] = []
        activity_timestamps: list[float | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
            if path == "/api/v1/devices/register":
                return httpx.Response(200, json={"device_id": "PC-01"})
            if path == "/api/v1/device-sessions":
                session_calls["count"] += 1
                if session_calls["count"] == 1:
                    return httpx.Response(503)
                return httpx.Response(200, json={"session_id": body["session_id"], "status": "active"})
            if path.endswith("/heartbeat"):
                heartbeats.append(path)
                return httpx.Response(200, json={"status": "active"})
            if path == "/api/v1/telemetry":
                # Simulate backend telemetry error on every call
                return httpx.Response(500)
            if path == "/api/v1/activity":
                activity_timestamps.append(body.get("recorded_at"))
                return httpx.Response(202, json={"status": "accepted"})
            if path == "/api/v1/decisions":
                decision_sessions.append(body.get("device_session_id"))
                return httpx.Response(202, json={"status": "accepted"})
            if path.endswith("/end"):
                return httpx.Response(200, json={"status": "updated"})
            return httpx.Response(202)

        buffer = EventBuffer(tmp_path / "events.jsonl")
        client = BackendClient("http://backend", buffer, transport=httpx.MockTransport(handler))
        config = AgentConfig(
            device_id="PC-01",
            pc_number="PC-01",
            device_name="PC-01",
            lab_name="LAB-01",
            backend_url="http://backend",
            telemetry_interval=0.5,
            mode_selection_timeout=15,
            buffer_max_events=100,
            log_level="INFO",
            buffer_path=tmp_path / "events.jsonl",
        )
        core = AgentCore(config, client=client)

        # Stop after 1 loop iteration once session gets confirmed on loop retry
        original_wait = core.stop_event.wait

        def stop_after_one_cycle(timeout=None):
            core.stop_event.set()
            return True

        core.stop_event.wait = stop_after_one_cycle  # type: ignore[method-assign]
        core.run()

        # Heartbeat succeeded in both start() and run() despite telemetry 500s
        assert len(heartbeats) >= 2
        # Activity included recorded_at timestamp
        assert activity_timestamps and activity_timestamps[0] is not None
        # Decision received the confirmed session_id after retry succeeded
        assert decision_sessions == [core.device_session_id]
    finally:
        srv_mod._HAS_WIN32 = original_win32


def test_flush_drops_unrecoverable_404_and_completes_duplicate_telemetry_retry(tmp_path: Path):
    """Unrecoverable 404 on orphan web/file/session-end events must be dropped, while transient
    503 telemetry retries cleanly on 202 already_accepted without blocking or duplicating."""
    buffer = EventBuffer(tmp_path / "events.jsonl")
    buffer.append("web_activity", {"event_id": "orphan-web", "device_id": "PC-01", "device_session_id": "dead-sess", "url": "https://example.com"})
    buffer.append("device_session_end", {"event_id": "orphan-end", "session_id": "dead-sess", "reason": "shutdown"})
    buffer.append(
        "telemetry",
        {
            "event_id": "tel-retry-ok",
            "device_id": "PC-01",
            "cpu_percent": 12.5,
            "memory_percent": 40.0,
            "disk_percent": 50.0,
            "bytes_sent": 2_011_591_028,
            "bytes_received": 6_653_425_693,
            "uptime_seconds": 600.0,
        },
    )

    attempts: list[tuple[str, int]] = []
    tel_calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/web-activity" or path.endswith("/end"):
            attempts.append((path, 404))
            return httpx.Response(404, json={"detail": "Device session not found"})
        if path == "/api/v1/telemetry":
            tel_calls["count"] += 1
            if tel_calls["count"] == 1:
                attempts.append((path, 503))
                return httpx.Response(503, json={"detail": "temporary outage"})
            attempts.append((path, 202))
            return httpx.Response(202, json={"status": "already_accepted", "event_id": "tel-retry-ok"})
        return httpx.Response(200)

    client = BackendClient("http://backend", buffer, transport=httpx.MockTransport(handler))
    try:
        sent_first = client.flush(max_attempts=1, base_delay=0)
        assert sent_first == 0
        pending_after_first = buffer.pending()
        assert [ev["payload"]["event_id"] for ev in pending_after_first] == ["tel-retry-ok"]

        sent_second = client.flush(max_attempts=1, base_delay=0)
        assert sent_second == 1
        assert buffer.pending() == []
        assert attempts[-1] == ("/api/v1/telemetry", 202)
    finally:
        client.close()


def test_device_token_persisted_and_added_to_buffered_retries(tmp_path: Path):
    buffer = EventBuffer(tmp_path / "events.jsonl")
    seen_headers: list[str | None] = []
    saw_registration = {"value": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/devices/register":
            saw_registration["value"] = True
            return httpx.Response(
                200,
                json={"device_id": "PC-01", "device_token": "raw-test-device-token"},
            )
        seen_headers.append(request.headers.get("X-Device-Token"))
        return httpx.Response(202, json={"status": "accepted"})

    token_path = tmp_path / "device.token"
    client = BackendClient(
        "http://backend",
        buffer,
        transport=httpx.MockTransport(handler),
        device_token_path=token_path,
    )
    try:
        assert client.register_device({
            "device_id": "PC-01",
            "pc_number": "PC-01",
            "device_name": "PC-01",
            "lab_name": "LAB-01",
        }) is True
        assert saw_registration["value"] is True
        assert token_path.read_text(encoding="utf-8") == "raw-test-device-token"

        assert client.send_activity({
            "device_id": "PC-01",
            "recorded_at": 1764736500.0,
        }) is True
        assert seen_headers[-1] == "raw-test-device-token"

        reloaded = BackendClient(
            "http://backend",
            buffer,
            transport=httpx.MockTransport(handler),
            device_token_path=token_path,
        )
        try:
            assert reloaded.load_persisted_device_token() is True
            assert reloaded._device_token == "raw-test-device-token"
        finally:
            reloaded.close()
    finally:
        client.close()


def test_flush_preserves_404_when_device_session_start_is_also_pending(tmp_path: Path):
    """If a matching device_session_start is pending in the buffer, 404 on child activity must retry rather than drop."""
    buffer = EventBuffer(tmp_path / "events.jsonl")
    buffer.append(
        "web_activity",
        {
            "event_id": "child-web",
            "device_id": "PC-01",
            "device_session_id": "pending-sess",
            "url": "https://example.com",
        },
    )
    buffer.append(
        "device_session_start",
        {
            "event_id": "start-sess",
            "session_id": "pending-sess",
            "device_id": "PC-01",
            "mode": "USER / STUDENT MODE",
        },
    )

    client = BackendClient(
        "http://backend",
        buffer,
        transport=httpx.MockTransport(lambda req: httpx.Response(404, json={"detail": "not yet created"})),
    )
    try:
        sent = client.flush(max_attempts=1, base_delay=0)
        assert sent == 0
        assert [ev["payload"]["event_id"] for ev in buffer.pending()] == ["child-web", "start-sess"]
    finally:
        client.close()


def test_agent_activity_buffers_and_flushes_with_recorded_at_preserving_existing_events(tmp_path: Path):
    """Verify AgentCore emits numeric recorded_at on activity events, preserves existing buffered events
    on outage, and replays exact recorded_at + event_id during flush."""
    import time
    from backend.app.schemas.schemas import ActivityCreate

    buf_path = tmp_path / "events.jsonl"
    buffer = EventBuffer(buf_path)
    # Seed pre-existing buffered event in events.jsonl
    buffer.append(
        "telemetry",
        {
            "event_id": "pre-existing-tel",
            "device_id": "PC-01",
            "collected_at": time.time() - 60.0,
            "cpu_percent": 10.0,
            "memory_percent": 20.0,
            "disk_percent": 30.0,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 50.0,
        },
    )

    fail_mode = {"fail": True}
    delivered_activity: list[dict] = []
    attempted_activity: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/activity":
            body = json.loads(request.content.decode("utf-8"))
            attempted_activity.append(body)
            if fail_mode["fail"]:
                return httpx.Response(503, json={"detail": "backend down"})
            delivered_activity.append(body)
            return httpx.Response(202, json={"status": "accepted"})
        if fail_mode["fail"] and request.url.path != "/api/v1/telemetry":
            return httpx.Response(503, json={"detail": "backend down"})
        return httpx.Response(202, json={"status": "accepted"})

    client = BackendClient("http://backend", buffer, transport=httpx.MockTransport(handler))
    try:
        captured_ts = time.time()
        ok = client.send_activity({
            "device_id": "PC-01",
            "recorded_at": captured_ts,
            "last_user_interaction": captured_ts - 2.0,
            "last_interaction": captured_ts - 2.0,
            "idle_seconds": 2.0,
        })
        assert ok is False

        pending = buffer.pending()
        assert [ev["payload"]["event_id"] for ev in pending][0] == "pre-existing-tel"
        assert len(pending) == 2
        buffered_act = pending[1]["payload"]
        assert buffered_act["recorded_at"] == captured_ts
        validated = ActivityCreate(**buffered_act)
        assert validated.recorded_at == captured_ts

        # Telemetry is delivered, then activity replay fails without mutating its buffered payload.
        failed_flush_sent = client.flush(max_attempts=1, base_delay=0)
        assert failed_flush_sent == 1
        assert attempted_activity[-1]["replayed"] is True
        assert buffer.pending()[0]["payload"] == buffered_act
        assert "replayed" not in buffer.pending()[0]["payload"]

        # Recover backend -> flush delivers the activity with exact recorded_at and original event ID.
        fail_mode["fail"] = False
        sent = client.flush(max_attempts=1, base_delay=0)
        assert sent == 1
        assert buffer.pending() == []
        assert len(delivered_activity) == 1
        assert delivered_activity[0]["event_id"] == buffered_act["event_id"]
        assert delivered_activity[0]["recorded_at"] == captured_ts
        assert delivered_activity[0]["replayed"] is True
    finally:
        client.close()
