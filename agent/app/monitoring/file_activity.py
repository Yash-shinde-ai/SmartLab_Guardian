from __future__ import annotations

from dataclasses import asdict, dataclass
import fnmatch
import logging
import os
from pathlib import Path
import queue
import threading
import time
from typing import Callable
from uuid import uuid4

logger = logging.getLogger("agent.monitoring.file_activity")


def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return Path(os.path.abspath(str(path)))


@dataclass(frozen=True)
class FileActivityEvent:
    event_id: str
    device_id: str
    device_session_id: str
    timestamp: float
    operation: str
    file_name: str
    file_extension: str
    directory: str
    process_name: str | None = None
    previous_file_name: str | None = None
    previous_directory: str | None = None
    subject_username: str | None = None
    source_mechanism: str = "watchdog_rdcw"

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class FileActivityMonitor:
    """Monitors Windows filesystem mutations via Watchdog (ReadDirectoryChangesW).

    NOTE: ReadDirectoryChangesW reliably observes file creation, modification,
    renames, and deletions. File opens/reads are intentionally NOT fabricated.
    """

    allowed_operations = {"FILE_CREATE", "FILE_MODIFY", "FILE_RENAME", "FILE_DELETE"}
    DEFAULT_NOISE_EXCLUDES: tuple[str, ...] = (
        "appdata",
        "$recycle.bin",
        "system volume information",
        ".git",
        "__pycache__",
        "node_modules",
        "*.tmp",
        "*.temp",
        "~$*",
        "*.crdownload",
        "*.part",
    )

    def __init__(
        self,
        enabled: bool,
        paths: tuple[str | Path, ...] = (),
        excludes: tuple[str, ...] = (),
        device_id: str = "",
        device_session_id: str = "",
        on_event: Callable[[FileActivityEvent], None] | None = None,
        *,
        session_id_provider: Callable[[], str] | None = None,
        username_provider: Callable[[], str | None] | None = None,
        coalesce_window_seconds: float = 0.25,
    ) -> None:
        self.enabled = enabled
        self.paths = tuple(_safe_resolve(Path(path)) for path in paths)
        self.excludes = tuple(item.strip().lower() for item in excludes if item and item.strip())
        self.device_id = device_id
        self.device_session_id = device_session_id
        self.on_event = on_event
        self.session_id_provider = session_id_provider
        self.username_provider = username_provider
        self.coalesce_window_seconds = max(0.0, float(coalesce_window_seconds))
        self._observer = None
        self._event_queue: queue.Queue[tuple[str, str, str | None, float]] | None = None
        self._dispatcher_stop: threading.Event | None = None
        self._dispatcher_thread: threading.Thread | None = None

    def _matching_root(self, resolved: Path) -> Path | None:
        for root in self.paths:
            if resolved == root or resolved.is_relative_to(root):
                return root
        return None

    def _excluded(self, resolved: Path) -> bool:
        if not self.excludes:
            return False
        root = self._matching_root(resolved)
        if root is not None:
            rel_parts = resolved.relative_to(root).parts
        elif not self.paths:
            rel_parts = resolved.parts
        else:
            rel_parts = resolved.parts

        name_lower = resolved.name.lower()
        lowered_parts = [part.lower() for part in rel_parts]
        for pattern in self.excludes:
            if any(chunk in pattern for chunk in ("*", "?", "[")):
                if fnmatch.fnmatch(name_lower, pattern) or any(fnmatch.fnmatch(part, pattern) for part in lowered_parts):
                    return True
            else:
                if pattern in lowered_parts:
                    return True
        return False

    def emit(
        self,
        operation: str,
        path: str | Path,
        process_name: str | None = None,
        timestamp: float | None = None,
        *,
        previous_path: str | Path | None = None,
    ) -> FileActivityEvent | None:
        if not self.enabled or operation not in self.allowed_operations:
            return None
        target = Path(path)
        resolved = _safe_resolve(target)
        if self.paths and self._matching_root(resolved) is None:
            return None
        if self._excluded(resolved):
            return None

        prev_file_name: str | None = None
        prev_directory: str | None = None
        if operation == "FILE_RENAME" and previous_path is not None:
            prev_target = _safe_resolve(Path(previous_path))
            prev_file_name = prev_target.name or None
            prev_directory = str(prev_target.parent) if str(prev_target.parent) else None

        session_id = self.session_id_provider() if self.session_id_provider else self.device_session_id
        subject_username = self.username_provider() if self.username_provider else None
        event = FileActivityEvent(
            str(uuid4()),
            self.device_id,
            session_id or self.device_session_id,
            timestamp if timestamp is not None else time.time(),
            operation,
            resolved.name or target.name,
            resolved.suffix or target.suffix,
            str(resolved.parent),
            process_name,
            previous_file_name=prev_file_name,
            previous_directory=prev_directory,
            subject_username=subject_username,
            source_mechanism="watchdog_rdcw",
        )
        if self.on_event:
            self.on_event(event)
        return event

    def start(self) -> None:
        if not self.enabled or self._observer is not None:
            return
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            return

        self._event_queue = queue.Queue(maxsize=4096)
        self._dispatcher_stop = threading.Event()
        self._dispatcher_thread = threading.Thread(
            target=self._dispatch_loop,
            name="smartlab-file-dispatcher",
            daemon=True,
        )
        self._dispatcher_thread.start()

        event_queue = self._event_queue

        class Handler(FileSystemEventHandler):
            @staticmethod
            def _push(operation: str, path: str, previous_path: str | None = None) -> None:
                try:
                    event_queue.put_nowait((operation, path, previous_path, time.time()))
                except queue.Full:
                    logger.warning("File activity queue full; dropping event for %s", operation)

            def on_created(self, event):
                if not event.is_directory:
                    self._push("FILE_CREATE", str(event.src_path))

            def on_modified(self, event):
                if not event.is_directory:
                    self._push("FILE_MODIFY", str(event.src_path))

            def on_deleted(self, event):
                if not event.is_directory:
                    self._push("FILE_DELETE", str(event.src_path))

            def on_moved(self, event):
                if not event.is_directory:
                    self._push("FILE_RENAME", str(event.dest_path), str(event.src_path))

        self._observer = Observer()
        for path in self.paths:
            if path.exists():
                self._observer.schedule(Handler(), str(path), recursive=True)
        self._observer.start()

    def _dispatch_loop(self) -> None:
        assert self._event_queue is not None
        assert self._dispatcher_stop is not None
        pending_modifies: dict[str, tuple[float, float, str]] = {}

        def flush_due(force_all: bool = False) -> None:
            now_mono = time.monotonic()
            for key, (first_mono, ts, path_str) in list(pending_modifies.items()):
                if force_all or (now_mono - first_mono >= self.coalesce_window_seconds):
                    pending_modifies.pop(key, None)
                    try:
                        self.emit("FILE_MODIFY", path_str, timestamp=ts)
                    except Exception:  # noqa: BLE001
                        logger.exception("Failed dispatching FILE_MODIFY event")

        while not self._dispatcher_stop.is_set() or not self._event_queue.empty():
            timeout = 0.05 if pending_modifies else 0.2
            try:
                operation, target_path, previous_path, ts = self._event_queue.get(timeout=timeout)
            except queue.Empty:
                flush_due(force_all=False)
                continue

            norm_key = os.path.normcase(str(_safe_resolve(Path(target_path))))
            if operation == "FILE_MODIFY" and self.coalesce_window_seconds > 0:
                existing = pending_modifies.get(norm_key)
                if existing is None:
                    pending_modifies[norm_key] = (time.monotonic(), ts, target_path)
                else:
                    pending_modifies[norm_key] = (existing[0], ts, target_path)
                flush_due(force_all=False)
                continue

            # Flush any buffered modify for the affected path (or old path on rename) before emitting terminal ops.
            for key_to_flush in {
                norm_key,
                os.path.normcase(str(_safe_resolve(Path(previous_path)))) if previous_path else None,
            }:
                if key_to_flush and key_to_flush in pending_modifies:
                    _, mod_ts, mod_path = pending_modifies.pop(key_to_flush)
                    try:
                        self.emit("FILE_MODIFY", mod_path, timestamp=mod_ts)
                    except Exception:  # noqa: BLE001
                        logger.exception("Failed flushing FILE_MODIFY event")

            try:
                self.emit(operation, target_path, timestamp=ts, previous_path=previous_path)
            except Exception:  # noqa: BLE001
                logger.exception("Failed dispatching %s event", operation)
            flush_due(force_all=False)

        flush_due(force_all=True)

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2)
            self._observer = None
        if self._dispatcher_stop is not None:
            self._dispatcher_stop.set()
        if self._dispatcher_thread is not None:
            self._dispatcher_thread.join(timeout=2)
            self._dispatcher_thread = None
        self._event_queue = None
        self._dispatcher_stop = None
