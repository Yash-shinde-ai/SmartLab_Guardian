from dataclasses import dataclass
import time

import psutil


@dataclass(frozen=True)
class ApplicationSession:
    process_name: str
    started_at: float
    ended_at: float | None = None

    @property
    def duration_seconds(self) -> float | None:
        if self.ended_at is None:
            return None
        return max(0.0, self.ended_at - self.started_at)


class ApplicationMonitor:
    def __init__(self, clock=time.time) -> None:
        self._clock = clock

    def active_process_name(self) -> str | None:
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return psutil.Process(pid.value).name() if pid.value else None
        except (AttributeError, OSError, psutil.Error):
            return None

    def update(self, current: ApplicationSession | None) -> ApplicationSession | None:
        name = self.active_process_name()
        now = self._clock()
        if name is None:
            return current
        if current is None or current.process_name != name:
            return ApplicationSession(name, now)
        return current

    def close(self, session: ApplicationSession, ended_at: float | None = None) -> ApplicationSession:
        return ApplicationSession(session.process_name, session.started_at, ended_at or self._clock())
