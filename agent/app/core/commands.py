"""Instructor commands from the dashboard's Command Center, executed on this PC.

Commands arrive in the control snapshot. When the agent runs in the signed-in user's session (dev runner) it acts
directly; as a Windows service (session 0) it cannot touch the user's desktop, so it queues the command for the
student UI process, which shows the message or locks the screen and reports back over IPC.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)
KINDS = frozenset({"MESSAGE", "LOCK_SCREEN"})


def lock_workstation() -> bool:
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.LockWorkStation())


def show_message(text: str) -> bool:
    """Non-blocking, always-on-top notice from the instructor."""
    if sys.platform != "win32":
        return False
    flags = 0x00000040 | 0x00040000 | 0x00001000  # MB_ICONINFORMATION | MB_TOPMOST | MB_SYSTEMMODAL
    threading.Thread(
        target=lambda: ctypes.windll.user32.MessageBoxW(None, text, "Message from your instructor", flags),
        name="smartlab-message", daemon=True,
    ).start()
    return True


@dataclass
class CommandRelay:
    """Tracks commands so each runs once, and holds those waiting for the student UI."""

    report: Callable[[str, str, str], Any]
    direct: bool
    lock: Callable[[], bool] = lock_workstation
    message: Callable[[str], bool] = show_message
    _seen: set[str] = field(default_factory=set)
    _queued: dict[str, dict] = field(default_factory=dict)
    _pending_reports: dict[str, tuple[str, str]] = field(default_factory=dict)
    _mutex: threading.Lock = field(default_factory=threading.Lock)

    def _deliver_report(self, command_id: str, status: str, result: str) -> bool:
        try:
            acknowledged = self.report(command_id, status, result)
        except Exception:
            acknowledged = False
        if acknowledged is False:
            with self._mutex:
                self._pending_reports[command_id] = (status, result)
            return False
        with self._mutex:
            self._pending_reports.pop(command_id, None)
        return True

    def flush_reports(self) -> int:
        with self._mutex:
            pending = list(self._pending_reports.items())
        flushed = 0
        for command_id, (status, result) in pending:
            if self._deliver_report(command_id, status, result):
                flushed += 1
        return flushed

    def receive(self, commands: Any) -> None:
        self.flush_reports()
        if not isinstance(commands, list):
            return
        for command in commands:
            if not isinstance(command, dict):
                continue
            command_id, kind = str(command.get("command_id", "")), command.get("kind")
            if not command_id or kind not in KINDS:
                continue
            with self._mutex:
                if command_id in self._seen:
                    continue
                self._seen.add(command_id)
            if self.direct:
                self._run_here(command_id, kind, str(command.get("message") or ""))
            else:
                with self._mutex:
                    self._queued[command_id] = {"command_id": command_id, "kind": kind, "message": command.get("message")}

    def _run_here(self, command_id: str, kind: str, text: str) -> None:
        try:
            ok = self.lock() if kind == "LOCK_SCREEN" else self.message(text)
        except OSError:
            ok = False
        result = ("Screen locked" if kind == "LOCK_SCREEN" else "Shown on screen") if ok else "Not supported on this PC"
        self._deliver_report(command_id, "COMPLETED" if ok else "FAILED", result)

    def pending(self) -> list[dict]:
        """Hand queued commands to the student UI. They stay queued until the UI reports a result."""
        with self._mutex:
            return list(self._queued.values())

    def done(self, command_id: str, status: str, result: str) -> bool:
        if status not in {"COMPLETED", "FAILED"}:
            raise ValueError("status")
        with self._mutex:
            if self._queued.pop(command_id, None) is None:
                return False
        self._deliver_report(command_id, status, result[:255])
        return True
