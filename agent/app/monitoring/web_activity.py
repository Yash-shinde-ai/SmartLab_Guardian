from dataclasses import asdict, dataclass
import time
from uuid import uuid4

import psutil


@dataclass(frozen=True)
class WebActivityEvent:
    event_id: str
    device_id: str
    device_session_id: str
    browser: str
    domain: str | None
    url_path: str | None
    timestamp: float

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class BrowserActivityAdapter:
    browser_processes = {
        "chrome.exe": "Chrome",
        "msedge.exe": "Edge",
        "firefox.exe": "Firefox",
    }

    def active_browser(self) -> str | None:
        try:
            names = {process.info["name"].lower() for process in psutil.process_iter(["name"]) if process.info["name"]}
        except psutil.Error:
            return None
        return next((browser for process, browser in self.browser_processes.items() if process in names), None)

    def collect(self, device_id: str, device_session_id: str, now: float | None = None) -> WebActivityEvent | None:
        browser = self.active_browser()
        if browser is None:
            return None
        # Safe Windows browser metadata does not expose a reliable URL without browser APIs or interception.
        return WebActivityEvent(str(uuid4()), device_id, device_session_id, browser, None, None, now or time.time())


class WebActivityMonitor:
    def __init__(self, enabled: bool, adapter: BrowserActivityAdapter | None = None) -> None:
        self.enabled = enabled
        self.adapter = adapter or BrowserActivityAdapter()
        self._last_browser: str | None = None

    def collect(self, device_id: str, device_session_id: str) -> WebActivityEvent | None:
        if not self.enabled:
            return None
        event = self.adapter.collect(device_id, device_session_id)
        if event is None or event.browser == self._last_browser:
            return None
        self._last_browser = event.browser
        return event
