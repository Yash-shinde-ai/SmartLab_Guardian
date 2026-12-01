"""User activity monitoring for SmartLab Guardian on Windows.

Tracks elapsed user idle time using the Win32 GetLastInputInfo API.
Provides robust handling for:
- 32-bit unsigned tick count wraparound (~49.7 days)
- ctypes signed integer interpretation overflow (>24.8 days)
- Windows Session 0 isolation / session mismatch detection
- Explicit failure / unavailable reporting (never fabricating zero idle time)
- Safe diagnostics without collecting keyboard/mouse contents
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger("agent.monitoring.activity")

# Win32 definitions
try:
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_uint),
            ("dwTime", ctypes.c_uint),
        ]

    _HAS_CTYPES = True
except ImportError:
    _HAS_CTYPES = False
    LASTINPUTINFO = None  # type: ignore[assignment, misc]


@dataclass(frozen=True)
class ActivityState:
    """Snapshot of user interaction and idle duration."""
    last_user_interaction: float | None
    last_interaction: float | None
    idle_seconds: float | None


class UserActivityMonitor:
    """Monitors Windows user input idle duration with session and wraparound safety."""

    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        last_input_fn: Optional[Callable[[], tuple[bool, int]]] = None,
        tick_fn: Optional[Callable[[], int]] = None,
        session_fn: Optional[Callable[[], tuple[int | None, int | None]]] = None,
    ) -> None:
        self._clock = clock
        self._custom_last_input = last_input_fn
        self._custom_tick = tick_fn
        self._custom_session = session_fn
        self._win32_initialized = False
        self._session_mismatch_logged = False
        self._latest_diagnostics: dict[str, Any] = {}

    def _init_win32(self) -> bool:
        if not _HAS_CTYPES or sys.platform != "win32":
            return False
        if self._win32_initialized:
            return True
        try:
            import ctypes
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            # Configure function prototypes
            user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
            user32.GetLastInputInfo.restype = ctypes.c_int

            kernel32.GetTickCount.restype = ctypes.c_uint
            if hasattr(kernel32, "GetCurrentProcessId"):
                kernel32.GetCurrentProcessId.restype = ctypes.c_uint
            if hasattr(kernel32, "ProcessIdToSessionId"):
                kernel32.ProcessIdToSessionId.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_uint)]
                kernel32.ProcessIdToSessionId.restype = ctypes.c_int
            if hasattr(kernel32, "WTSGetActiveConsoleSessionId"):
                kernel32.WTSGetActiveConsoleSessionId.restype = ctypes.c_uint

            self._win32_initialized = True
            return True
        except Exception as e:
            logger.error("Failed to initialize Win32 activity APIs: %s", e)
            return False

    def get_session_context(self) -> tuple[int | None, int | None]:
        """Returns (process_session_id, active_console_session_id)."""
        if self._custom_session is not None:
            return self._custom_session()

        if not self._init_win32():
            return (None, None)

        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            pid = kernel32.GetCurrentProcessId()
            sess_id = ctypes.c_uint(0)
            if kernel32.ProcessIdToSessionId(pid, ctypes.byref(sess_id)):
                proc_session = int(sess_id.value)
            else:
                proc_session = None

            console_session_id = kernel32.WTSGetActiveConsoleSessionId()
            # 0xFFFFFFFF represents no active console session attached
            console_session = int(console_session_id) if console_session_id != 0xFFFFFFFF else None
            return (proc_session, console_session)
        except Exception:
            return (None, None)

    def _read_raw_input(self) -> tuple[bool, int, int]:
        """Returns (success, dwTime, current_tick)."""
        if self._custom_last_input is not None and self._custom_tick is not None:
            ok, dw_time = self._custom_last_input()
            tick = self._custom_tick()
            return ok, dw_time, tick

        if not self._init_win32():
            return False, 0, 0

        try:
            import ctypes
            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            success = bool(ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)))
            current_tick = int(ctypes.windll.kernel32.GetTickCount())
            raw_dw_time = int(lii.dwTime)
            return success, raw_dw_time, current_tick
        except Exception as e:
            logger.debug("Win32 GetLastInputInfo invocation error: %s", e)
            return False, 0, 0

    def current_state(self) -> ActivityState:
        now = self._clock()
        proc_session, console_session = self.get_session_context()

        # Check for Session 0 isolation mismatch (running as service without interactive desktop)
        if proc_session == 0 and console_session is not None and console_session != 0:
            if not self._session_mismatch_logged:
                logger.warning(
                    "Session mismatch: Agent running in Session 0 (service) while active console is Session %s. "
                    "GetLastInputInfo cannot monitor interactive user session across Session 0 boundary. "
                    "Reporting unavailable idle duration.",
                    console_session,
                )
                self._session_mismatch_logged = True
            self._latest_diagnostics = {
                "provider": "win32_GetLastInputInfo",
                "success": False,
                "error": "session_0_isolation_mismatch",
                "process_session": proc_session,
                "console_session": console_session,
            }
            return ActivityState(last_user_interaction=None, last_interaction=None, idle_seconds=None)

        success, raw_dw_time, current_tick = self._read_raw_input()

        if not success:
            logger.debug("GetLastInputInfo reported failure or is unavailable on this platform.")
            self._latest_diagnostics = {
                "provider": "win32_GetLastInputInfo" if _HAS_CTYPES else "none",
                "success": False,
                "error": "call_failed_or_unsupported",
                "process_session": proc_session,
                "console_session": console_session,
            }
            return ActivityState(last_user_interaction=None, last_interaction=None, idle_seconds=None)

        # Unsigned 32-bit tick arithmetic modulo 2^32 handles tick wraparound
        elapsed_ms = (current_tick - raw_dw_time) & 0xFFFFFFFF
        idle_seconds = max(0.0, elapsed_ms / 1000.0)
        last_interaction = max(0.0, now - idle_seconds)

        self._latest_diagnostics = {
            "provider": "win32_GetLastInputInfo",
            "success": True,
            "raw_dw_time": raw_dw_time,
            "current_tick": current_tick,
            "elapsed_ms": elapsed_ms,
            "idle_seconds": idle_seconds,
            "process_session": proc_session,
            "console_session": console_session,
        }

        logger.debug(
            "User activity check: success=True, tick=%s, dwTime=%s, elapsed_ms=%s, idle_s=%.2f, session=(%s, %s)",
            current_tick,
            raw_dw_time,
            elapsed_ms,
            idle_seconds,
            proc_session,
            console_session,
        )

        return ActivityState(
            last_user_interaction=last_interaction,
            last_interaction=last_interaction,
            idle_seconds=idle_seconds,
        )

    def get_diagnostics(self) -> dict[str, Any]:
        """Returns safe diagnostic information for the last evaluation."""
        return dict(self._latest_diagnostics)
