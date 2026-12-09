import json
import os
from pathlib import Path
import threading
from typing import Any
from uuid import uuid4


class EventBuffer:
    def __init__(self, path: str | Path, max_events: int = 1000) -> None:
        self.path = Path(path)
        self.max_events = max(1, max_events)
        self._lock = threading.RLock()

    def append(self, event_type: str, payload: dict[str, Any]) -> bool:
        with self._lock:
            events = self.pending()
            if len(events) >= self.max_events:
                return False
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"event_id": str(uuid4()), "event_type": event_type, "payload": payload}) + "\n")
                stream.flush()
            return True

    def pending(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.path.exists():
                return []
            events: list[dict[str, Any]] = []
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    # Skip truncated or corrupted lines left after an unexpected crash.
                    continue
                if isinstance(parsed, dict):
                    events.append(parsed)
            return events

    def clear(self) -> None:
        with self._lock:
            if self.path.exists():
                self.path.unlink()

    def remove(self, event_id: str) -> None:
        with self._lock:
            events = [event for event in self.pending() if event.get("event_id") != event_id]
            if events:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                tmp_path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
                os.replace(tmp_path, self.path)
            else:
                self.clear()
