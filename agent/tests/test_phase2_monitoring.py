from pathlib import Path
import time

from agent.app.monitoring.file_activity import FileActivityMonitor
from agent.app.monitoring.web_activity import BrowserActivityAdapter, WebActivityMonitor


def test_file_events_are_metadata_only_and_correlated(tmp_path):
    monitor = FileActivityMonitor(True, (tmp_path,), ("Downloads",), "PC-01", "session-1")
    event = monitor.emit("FILE_CREATE", tmp_path / "report.txt", "editor.exe", 10)
    assert event is not None
    assert event.device_id == "PC-01"
    assert event.device_session_id == "session-1"
    assert event.file_name == "report.txt"
    assert event.file_extension == ".txt"


def test_file_monitor_rejects_excluded_and_unconfigured_paths(tmp_path):
    monitor = FileActivityMonitor(True, (tmp_path,), ("Downloads",))
    assert monitor.emit("FILE_OPEN", tmp_path / "x.txt") is None
    assert monitor.emit("FILE_CREATE", tmp_path / "Downloads" / "x.txt") is None
    assert monitor.emit("FILE_DELETE", Path("C:/outside.txt")) is None
    assert FileActivityMonitor(False, (tmp_path,)).emit("FILE_CREATE", tmp_path / "x") is None


def test_web_monitor_is_disabled_without_collecting_content():
    monitor = WebActivityMonitor(False)
    assert monitor.collect("PC-01", "session-1") is None


def test_browser_adapter_supports_known_process_names(monkeypatch):
    class Process:
        def __init__(self, name):
            self.info = {"name": name}
    monkeypatch.setattr("psutil.process_iter", lambda fields: iter([Process("chrome.exe")]))
    adapter = BrowserActivityAdapter()
    event = adapter.collect("PC-01", "session-1", 10)
    assert event is not None
    assert event.browser == "Chrome"
    assert event.domain is None
    assert len(event.event_id) == 36


def test_filesystem_events_cover_create_modify_rename_delete(tmp_path):
    events = []
    monitor = FileActivityMonitor(True, (tmp_path,), (), "PC-01", "session-1", events.append)
    monitor.start()

    def wait_for_operation(operation: str, timeout: float = 5.0, interval: float = 0.05) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(event.operation == operation for event in events):
                return
            time.sleep(interval)
        raise AssertionError(f"Timed out waiting for {operation} event")

    target = tmp_path / "sample.txt"
    target.write_text("one", encoding="utf-8")
    wait_for_operation("FILE_CREATE")

    target.write_text("two", encoding="utf-8")
    wait_for_operation("FILE_MODIFY")

    renamed = tmp_path / "renamed.txt"
    target.rename(renamed)
    wait_for_operation("FILE_RENAME")

    renamed.unlink()
    wait_for_operation("FILE_DELETE")

    monitor.stop()
    operations = {event.operation for event in events}
    assert {"FILE_CREATE", "FILE_MODIFY", "FILE_RENAME", "FILE_DELETE"}.issubset(operations)
    assert all(event.device_id == "PC-01" and event.device_session_id == "session-1" for event in events)