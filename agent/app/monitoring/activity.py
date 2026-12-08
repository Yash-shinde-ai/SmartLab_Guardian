from dataclasses import dataclass
import time


@dataclass(frozen=True)
class ActivityState:
    last_user_interaction: float | None
    last_interaction: float | None
    idle_seconds: float | None


class UserActivityMonitor:
    def __init__(self, clock=time.time) -> None:
        self._clock = clock

    def current_state(self) -> ActivityState:
        now = self._clock()
        try:
            import ctypes
            class LastInputInfo(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            info = LastInputInfo(ctypes.sizeof(LastInputInfo), 0)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                elapsed = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
                last = now - elapsed / 1000
                return ActivityState(last, last, max(0.0, now - last))
        except (AttributeError, OSError):
            pass
        return ActivityState(None, None, None)
