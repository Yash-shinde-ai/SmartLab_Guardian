import json
from pathlib import Path
from typing import Any
from uuid import uuid4


class EventBuffer:
    def __init__(self, path: str | Path, max_events: int = 1000) -> None:
        self.path = Path(path)
        self.max_events = max(1, max_events)

    def append(self, event_type: str, payload: dict[str, Any]) -> bool:
        events = self.pending()
        if len(events) >= self.max_events:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"event_id": str(uuid4()), "event_type": event_type, "payload": payload}) + "\n")
        return True

    def pending(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()

    def remove(self, event_id: str) -> None:
        events = [event for event in self.pending() if event.get("event_id") != event_id]
        if events:
            self.path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
        else:
            self.clear()
