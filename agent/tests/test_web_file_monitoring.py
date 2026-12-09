from __future__ import annotations

import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig
from agent.app.monitoring.browser_bridge import BrowserExtensionBridge
from agent.app.monitoring.file_activity import FileActivityMonitor
from agent.app.monitoring.web_activity import (
    BrowserSessionReconciler,
    sanitize_url_metadata,
)


def _request_json(url: str, *, method: str = "GET", payload: dict | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with opener.open(req, timeout=3) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else {}


def test_event_buffer_thread_safety_and_corrupt_line_tolerance(tmp_path: Path):
    buf_path = tmp_path / "events.jsonl"
    buf_path.write_text('{"event_id":"ok-1","event_type":"web_activity","payload":{"domain":"mit.edu"}}\n{corrupt_json\n', encoding="utf-8")
    buffer = EventBuffer(buf_path, max_events=500)

    initial = buffer.pending()
    assert len(initial) == 1
    assert initial[0]["event_id"] == "ok-1"

    def writer(worker_idx: int) -> None:
        for idx in range(25):
            buffer.append("file_activity", {"worker": worker_idx, "idx": idx})

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    pending = buffer.pending()
    assert len(pending) == 101
    buffer.remove("ok-1")
    after_remove = buffer.pending()
    assert len(after_remove) == 100
    assert all(ev["event_id"] != "ok-1" for ev in after_remove)


def test_sanitize_url_metadata_strips_secrets_and_respects_excluded_domains():
    cleaned = sanitize_url_metadata(
        "https://user:secret@docs.python.org/3/library/os.html?token=abc123&page=2&access_token=xyz#section",
        raw_title="  OS   Module Docs  ",
    )
    assert cleaned is not None
    assert cleaned["domain"] == "docs.python.org"
    assert cleaned["url_path"] == "/3/library/os.html?page=2"
    assert cleaned["full_url"] == "https://docs.python.org/3/library/os.html?page=2"
    assert cleaned["page_title"] == "OS Module Docs"

    excluded = sanitize_url_metadata(
        "https://accounts.google.com/signin/v2/identifier?email=student@college.edu",
        raw_title="Sign in - Google Accounts",
        privacy_excluded_domains=["accounts.google.com"],
    )
    assert excluded is not None
    assert excluded["domain"] == "accounts.google.com"
    assert excluded["url_path"] is None
    assert excluded["full_url"] is None
    assert excluded["page_title"] is None

    assert sanitize_url_metadata("chrome://settings/passwords") is None


def test_browser_session_reconciler_clamps_os_lock_and_recovers_orphans(tmp_path: Path):
    state_path = tmp_path / "browser_sessions.json"
    emitted: list[dict] = []
    locked = {"value": False}
    idle = {"value": 2.0}

    reconciler = BrowserSessionReconciler(
        device_id="PC-01",
        state_path=state_path,
        emit_event=emitted.append,
        get_session_id=lambda: "sess-1",
        get_username=lambda: "LAB\\student01",
        get_idle_seconds=lambda: idle["value"],
        is_locked=lambda: locked["value"],
        get_policy=lambda: {"capture_full_url": True, "restricted_domains": ["blocked.example"]},
    )

    t0 = 1_760_000_000.0
    ev1 = reconciler.ingest_extension_event(
        {
            "event_id": "11111111-1111-1111-1111-111111111111",
            "visit_id": "visit-1",
            "browser": "Chrome",
            "full_url": "https://portal.edu/lab1",
            "page_title": "Lab 1",
            "event_type": "PAGE_VISIT",
            "status": "ACTIVE",
            "visit_started_at": t0,
            "last_activity_at": t0 + 15,
            "active_duration_seconds": 15.0,
            "timestamp": t0 + 15,
        },
        now=t0 + 15,
    )
    assert ev1 is not None
    assert ev1.active_duration_seconds == 15.0
    assert ev1.subject_username == "LAB\\student01"

    # Simulate OS lock during next 20s heartbeat — extra active duration must shift to idle_duration_seconds
    locked["value"] = True
    ev2 = reconciler.ingest_extension_event(
        {
            "event_id": "22222222-2222-2222-2222-222222222222",
            "visit_id": "visit-1",
            "browser": "Chrome",
            "full_url": "https://portal.edu/lab1",
            "event_type": "HEARTBEAT",
            "status": "ACTIVE",
            "visit_started_at": t0,
            "last_activity_at": t0 + 35,
            "active_duration_seconds": 35.0,
            "timestamp": t0 + 35,
        },
        now=t0 + 35,
    )
    assert ev2 is not None
    assert ev2.active_duration_seconds == 15.0
    assert ev2.idle_duration_seconds == 20.0
    assert state_path.exists()

    # Simulate process restart recovering orphaned active visit without inflating active time
    reloaded = BrowserSessionReconciler(
        device_id="PC-01",
        state_path=state_path,
        emit_event=emitted.append,
        get_session_id=lambda: "sess-2",
    )
    recovered = reloaded.reconcile_interrupted(now=t0 + 100)
    assert recovered == 1
    assert emitted[-1]["event_type"] == "VISIT_INTERRUPTED"
    assert emitted[-1]["status"] == "INTERRUPTED"
    assert emitted[-1]["active_duration_seconds"] == 15.0
    assert emitted[-1]["ended_at"] == t0 + 35
    assert not state_path.exists()


def test_browser_extension_bridge_origin_security_and_events(tmp_path: Path):
    emitted: list[dict] = []
    violations: list[dict] = []
    reconciler = BrowserSessionReconciler(
        device_id="PC-01",
        state_path=tmp_path / "browser_sessions.json",
        emit_event=emitted.append,
        get_session_id=lambda: "sess-bridge",
    )
    bridge = BrowserExtensionBridge(
        port=0,
        reconciler=reconciler,
        get_status=lambda: {"status": "ok", "device_id": "PC-01"},
        get_policy=lambda: {
            "restricted_domains": ["youtube.com"],
            "enforce": True,
            "exam_mode": False,
            "capture_full_url": True,
            "privacy_excluded_domains": [],
        },
        on_violation=lambda payload: violations.append(payload) or {"status": "accepted"},
    )
    bridge.start()
    try:
        base = f"http://127.0.0.1:{bridge.port}"
        # Reject untrusted webpage origin
        code, body = _request_json(f"{base}/v1/extension/status", headers={"Origin": "https://evil.example"})
        assert code == 403
        assert "Origin not allowed" in body["detail"]

        # Accept Chrome extension origin
        code, status_body = _request_json(
            f"{base}/v1/extension/status",
            headers={"Origin": "chrome-extension://abcdefghijklmnop"},
        )
        assert code == 200
        assert status_body["device_id"] == "PC-01"

        code, ev_body = _request_json(
            f"{base}/v1/extension/events",
            method="POST",
            headers={"Origin": "chrome-extension://abcdefghijklmnop"},
            payload={
                "event_id": "33333333-3333-3333-3333-333333333333",
                "visit_id": "visit-bridge-1",
                "browser": "Edge",
                "full_url": "https://docs.python.org/3/",
                "page_title": "Python 3 Docs",
                "event_type": "PAGE_VISIT",
                "status": "ACTIVE",
                "visit_started_at": time.time() - 5,
                "active_duration_seconds": 5.0,
                "timestamp": time.time(),
            },
        )
        assert code == 202
        assert ev_body["accepted"] == 1
        assert len(emitted) == 1
        assert emitted[0]["domain"] == "docs.python.org"

        code, viol_body = _request_json(
            f"{base}/v1/extension/violations",
            method="POST",
            headers={"Origin": "chrome-extension://abcdefghijklmnop"},
            payload={"event_id": "44444444-4444-4444-4444-444444444444", "domain": "youtube.com", "blocked": True},
        )
        assert code == 202
        assert viol_body["status"] == "accepted"
        assert violations[0]["domain"] == "youtube.com"
    finally:
        bridge.stop()


def test_file_monitor_root_relative_excludes_rename_metadata_and_coalescing(tmp_path: Path):
    events = []
    # Note: tmp_path itself often sits inside C:\Users\<user>\AppData\Local\Temp\...
    # Matching relative to root guarantees AppData inside tmp_path is excluded without dropping tmp_path!
    monitor = FileActivityMonitor(
        enabled=True,
        paths=(tmp_path,),
        excludes=FileActivityMonitor.DEFAULT_NOISE_EXCLUDES,
        device_id="PC-01",
        device_session_id="sess-file",
        on_event=events.append,
        username_provider=lambda: "LAB\\student01",
        coalesce_window_seconds=0.15,
    )

    assert monitor.emit("FILE_OPEN", tmp_path / "doc.txt") is None
    assert monitor.emit("FILE_CREATE", tmp_path / "AppData" / "cache.dat") is None
    assert monitor.emit("FILE_CREATE", tmp_path / "~$draft.docx") is None
    assert monitor.emit("FILE_CREATE", tmp_path / "download.crdownload") is None

    monitor.start()
    try:
        work_file = tmp_path / "notes.txt"
        work_file.write_text("v1", encoding="utf-8")
        # Rapid burst writes should coalesce into minimal modify events
        for idx in range(5):
            work_file.write_text(f"v{idx + 2}", encoding="utf-8")
            time.sleep(0.02)
        time.sleep(0.3)

        renamed = tmp_path / "final_notes.txt"
        work_file.rename(renamed)
        deadline = time.time() + 5.0
        while time.time() < deadline and not any(ev.operation == "FILE_RENAME" for ev in events):
            time.sleep(0.05)

        renamed.unlink()
        deadline = time.time() + 5.0
        while time.time() < deadline and not any(ev.operation == "FILE_DELETE" for ev in events):
            time.sleep(0.05)
    finally:
        monitor.stop()

    renames = [ev for ev in events if ev.operation == "FILE_RENAME"]
    modifies = [ev for ev in events if ev.operation == "FILE_MODIFY"]
    deletes = [ev for ev in events if ev.operation == "FILE_DELETE"]
    assert len(modifies) <= 2
    assert len(renames) == 1
    assert renames[0].file_name == "final_notes.txt"
    assert renames[0].previous_file_name == "notes.txt"
    assert renames[0].subject_username == "LAB\\student01"
    assert len(deletes) == 1
    assert deletes[0].file_name == "final_notes.txt"


def test_agent_core_reconciles_interrupted_sessions_and_buffers_offline(tmp_path: Path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    # Pre-seed persisted active session + active visit from crashed agent run
    (data_dir / "active_device_session.json").write_text(
        json.dumps({"session_id": "crashed-sess-1", "last_seen_at": 1_760_000_050.0}),
        encoding="utf-8",
    )
    (data_dir / "browser_sessions.json").write_text(
        json.dumps({
            "visit-orphan": {
                "visit_id": "visit-orphan",
                "device_session_id": "crashed-sess-1",
                "browser": "Chrome",
                "domain": "wikipedia.org",
                "url_path": "/wiki/Python",
                "full_url": "https://wikipedia.org/wiki/Python",
                "visit_started_at": 1_760_000_000.0,
                "last_activity_at": 1_760_000_040.0,
                "active_duration_seconds": 30.0,
                "inactive_duration_seconds": 10.0,
                "idle_duration_seconds": 0.0,
            }
        }),
        encoding="utf-8",
    )
    token_path = data_dir / "device.token"
    token_path.write_text("test-device-token-1234567890", encoding="utf-8")

    class OfflineStubClient:
        def __init__(self, buffer: EventBuffer) -> None:
            self.buffer = buffer
            self.has_device_token = True
            self.is_auth_blocked = False
            self.auth_state = "OFFLINE_CACHED"
            self.auth_diagnostic = ""
            self.sent_web: list[dict] = []
            self.sent_file: list[dict] = []

        def load_persisted_device_token(self) -> bool:
            return True

        def sync_credentials_from_disk(self) -> bool:
            return False

        def register_device(self, _payload: dict) -> bool:
            return False

        def cached_control_snapshot(self):
            return None

        def send_web_activity(self, payload: dict) -> bool:
            self.sent_web.append(payload)
            return self.buffer.append("web_activity", payload)

        def send_file_activity(self, payload: dict) -> bool:
            self.sent_file.append(payload)
            return self.buffer.append("file_activity", payload)

        def close(self) -> None:
            pass

        def flush(self, max_attempts: int = 1) -> int:
            return 0

    buffer = EventBuffer(data_dir / "events.jsonl")
    client = OfflineStubClient(buffer)
    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://127.0.0.1:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=200,
        log_level="INFO",
        buffer_path=data_dir / "events.jsonl",
        device_token_path=token_path,
        enrollment_code_path=data_dir / "enrollment.code",
        web_monitor_enabled=True,
        file_monitor_enabled=True,
        file_monitor_paths=(work_dir,),
        browser_bridge_enabled=True,
        browser_bridge_port=0,
    )

    core = AgentCore(config, client=client, interactive_session=False)
    core.start()
    try:
        # Both crashed device session end and orphaned browser visit should be queued in buffer
        pending = buffer.pending()
        types = [item["event_type"] for item in pending]
        assert "device_session_end" in types
        assert "web_activity" in types
        orphan_web = next(item["payload"] for item in pending if item["event_type"] == "web_activity")
        assert orphan_web["visit_id"] == "visit-orphan"
        assert orphan_web["status"] == "INTERRUPTED"
        assert core.browser_bridge is not None
        assert core.browser_bridge.port > 0
    finally:
        core.stop()
