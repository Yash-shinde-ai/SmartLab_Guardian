from dataclasses import asdict, dataclass
from pathlib import Path
import time
from typing import Callable
from uuid import uuid4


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

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class FileActivityMonitor:
    allowed_operations = {"FILE_CREATE", "FILE_MODIFY", "FILE_RENAME", "FILE_DELETE"}

    def __init__(self, enabled: bool, paths: tuple[str | Path, ...] = (), excludes: tuple[str, ...] = (), device_id: str = "", device_session_id: str = "", on_event: Callable[[FileActivityEvent], None] | None = None) -> None:
        self.enabled = enabled
        self.paths = tuple(Path(path).resolve() for path in paths)
        self.excludes = {item.lower() for item in excludes}
        self.device_id = device_id
        self.device_session_id = device_session_id
        self.on_event = on_event
        self._observer = None

    def _excluded(self, path: Path) -> bool:
        return any(part.lower() in self.excludes for part in path.parts)

    def emit(self, operation: str, path: str | Path, process_name: str | None = None, timestamp: float | None = None) -> FileActivityEvent | None:
        if not self.enabled or operation not in self.allowed_operations:
            return None
        target = Path(path)
        if self.paths and not any(target.resolve().is_relative_to(root) for root in self.paths):
            return None
        if self._excluded(target):
            return None
        event = FileActivityEvent(str(uuid4()), self.device_id, self.device_session_id, timestamp or time.time(), operation, target.name, target.suffix, str(target.parent), process_name)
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

        monitor = self
        class Handler(FileSystemEventHandler):
            def on_created(self, event):
                if not event.is_directory:
                    monitor.emit("FILE_CREATE", event.src_path)
            def on_modified(self, event):
                if not event.is_directory:
                    monitor.emit("FILE_MODIFY", event.src_path)
            def on_deleted(self, event):
                if not event.is_directory:
                    monitor.emit("FILE_DELETE", event.src_path)
            def on_moved(self, event):
                if not event.is_directory:
                    monitor.emit("FILE_RENAME", event.dest_path)

        self._observer = Observer()
        for path in self.paths:
            if path.exists():
                self._observer.schedule(Handler(), str(path), recursive=True)
        self._observer.start()

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2)
            self._observer = None