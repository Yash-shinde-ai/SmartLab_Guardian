"""Windows sign-in monitoring.

Detects sign-in, sign-out, lock/unlock and a second account signing in while
another session is still open (fast user switching, RDP, runas sessions).
Only account names and the event kind are reported; nothing typed or viewed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Iterable

import psutil

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionEvent:
    kind: str
    windows_user: str | None


def signed_in_users() -> set[str] | None:
    """Distinct Windows account names with an open session, or None when unreadable."""
    try:
        return {entry.name.casefold() for entry in psutil.users() if entry.name}
    except (psutil.Error, OSError):
        return None


def workstation_locked() -> bool | None:
    """True while the interactive desktop is locked; None when it cannot be determined."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        desktop = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not desktop:
            return True
        try:
            return not bool(user32.SwitchDesktop(desktop))
        finally:
            user32.CloseDesktop(desktop)
    except (AttributeError, OSError):
        return None


class SessionWatcher:
    """Compares successive snapshots and returns the changes as events.

    The first observation is a baseline: accounts already signed in when the agent
    starts are reported as USER_LOGON once, so the dashboard knows who is present.
    """

    def __init__(
        self,
        read_users: Callable[[], set[str] | None] = signed_in_users,
        read_locked: Callable[[], bool | None] = workstation_locked,
        *,
        watch_lock: bool = True,
    ) -> None:
        self._read_users = read_users
        self._read_locked = read_locked
        self._watch_lock = watch_lock
        self._users: set[str] | None = None
        self._locked: bool | None = None
        self._concurrent_reported: set[str] = set()
        self._primary: str | None = None  # the account that was signed in first

    def poll(self) -> list[SessionEvent]:
        events: list[SessionEvent] = []
        users = self._read_users()
        if users is not None:
            previous = self._users or set()
            for name in sorted(users - previous):
                events.append(SessionEvent("USER_LOGON", name))
            for name in sorted(previous - users):
                events.append(SessionEvent("USER_LOGOFF", name))
                self._concurrent_reported.discard(name)
            if self._primary not in users:
                survivors = sorted(previous & users)
                self._primary = survivors[0] if survivors else (sorted(users)[0] if users else None)
            if len(users) > 1:
                # Every account other than the one signed in first is a concurrent sign-in.
                for name in sorted(users - {self._primary} - self._concurrent_reported):
                    events.append(SessionEvent("CONCURRENT_LOGON", name))
                    self._concurrent_reported.add(name)
            else:
                self._concurrent_reported.clear()
            self._users = users
        if self._watch_lock:
            locked = self._read_locked()
            if locked is not None and self._locked is not None and locked != self._locked:
                current = sorted(self._users)[0] if self._users and len(self._users) == 1 else None
                events.append(SessionEvent("SESSION_LOCK" if locked else "SESSION_UNLOCK", current))
            if locked is not None:
                self._locked = locked
        return events

    @property
    def primary(self) -> str | None:
        """The student this PC belongs to right now: the account that signed in first."""
        return self._primary

    @property
    def users(self) -> Iterable[str]:
        return tuple(sorted(self._users or ()))
