"""Mode state machine and thread-safe ModeManager for SmartLab Guardian.

The Agent starts in Student mode. Administrator authentication takes place in
the browser; IPC never accepts administrator credentials. Pending native access
attempts remain unauthenticated and can only be cancelled or expire. The
manager retains legacy active-session transitions so those sessions can be
expired or logged out safely.

State transitions:
  USER → ADMIN_PENDING    (REQUEST_ADMIN_MODE via IPC)
  ADMIN_PENDING → USER    (CANCEL_ADMIN_MODE or timeout)
  ADMIN_ACTIVE → ADMIN_EXPIRED   (session expiration check)
  ADMIN_ACTIVE → ADMIN_LOGGED_OUT (LOGOUT_ADMIN via IPC)
  ADMIN_EXPIRED → USER
  ADMIN_LOGGED_OUT → USER
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class AgentMode(StrEnum):
    STUDENT = "USER / STUDENT MODE"
    ADMINISTRATOR = "ADMINISTRATOR MODE"


class ModeState(StrEnum):
    USER             = "USER"
    ADMIN_PENDING    = "ADMIN_PENDING"
    ADMIN_AUTHORIZING = "ADMIN_AUTHORIZING"
    ADMIN_ACTIVE     = "ADMIN_ACTIVE"
    ADMIN_EXPIRED    = "ADMIN_EXPIRED"
    ADMIN_LOGGED_OUT = "ADMIN_LOGGED_OUT"


# ---------------------------------------------------------------------------
# Low-level state machine (no threading — used by ModeManager under lock)
# ---------------------------------------------------------------------------

class ModeStateMachine:
    """Tracks mode transitions.  Not thread-safe; callers must hold a lock."""

    def __init__(self) -> None:
        self.state = ModeState.USER

    def admin_attempt(self) -> ModeState:
        self.state = ModeState.ADMIN_PENDING
        return self.state

    def authorize(self) -> ModeState:
        self.state = ModeState.ADMIN_ACTIVE
        return self.state

    def expire(self) -> ModeState:
        self.state = ModeState.ADMIN_EXPIRED
        return self.state

    def logout(self) -> ModeState:
        self.state = ModeState.ADMIN_LOGGED_OUT
        return self.state

    def reset_to_user(self) -> ModeState:
        self.state = ModeState.USER
        return self.state


# ---------------------------------------------------------------------------
# Admin session snapshot (no secret token — safe to return over IPC)
# ---------------------------------------------------------------------------

@dataclass
class AdminSessionSnapshot:
    admin_session_id: str
    admin_id: str
    role: str
    device_id: str
    started_at: str   # ISO-8601
    expires_at: str   # ISO-8601
    status: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "admin_session_id": self.admin_session_id,
            "admin_id": self.admin_id,
            "role": self.role,
            "device_id": self.device_id,
            "started_at": self.started_at,
            "expires_at": self.expires_at,
            "status": self.status,
        }


# ---------------------------------------------------------------------------
# Thread-safe ModeManager — used by AgentCore and queried by IPC server
# ---------------------------------------------------------------------------

class ModeManager:
    """Thread-safe wrapper around ModeStateMachine.

    The IPC server calls ``state_snapshot()`` from its own thread; AgentCore
    calls ``authorize_admin()`` etc. from the monitoring thread.  All access
    is guarded by a single RLock.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._machine = ModeStateMachine()
        self._admin_session: AdminSessionSnapshot | None = None
        self._current_event_id: str | None = None
        self._pending_attempt_started_at: float | None = None

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    @property
    def state(self) -> ModeState:
        with self._lock:
            return self._machine.state

    @property
    def agent_mode(self) -> AgentMode:
        with self._lock:
            if self._machine.state == ModeState.ADMIN_ACTIVE:
                return AgentMode.ADMINISTRATOR
            return AgentMode.STUDENT

    def admin_session_snapshot(self) -> AdminSessionSnapshot | None:
        with self._lock:
            return self._admin_session

    def state_snapshot(self) -> dict[str, Any]:
        with self._lock:
            snap: dict[str, Any] = {"mode_state": str(self._machine.state), "agent_mode": str(self.agent_mode)}
            if self._admin_session:
                snap["admin_session"] = self._admin_session.as_dict()
            return snap

    # ------------------------------------------------------------------
    # Transitions
    # ------------------------------------------------------------------

    def begin_admin_attempt(self, event_id: str, *, now_monotonic: float | None = None) -> ModeState:
        with self._lock:
            self._current_event_id = event_id
            self._pending_attempt_started_at = time.monotonic() if now_monotonic is None else now_monotonic
            return self._machine.admin_attempt()

    def authorize_admin(self, session: AdminSessionSnapshot) -> ModeState:
        with self._lock:
            self._admin_session = session
            self._current_event_id = None
            self._pending_attempt_started_at = None
            return self._machine.authorize()

    def cancel_admin_attempt(self) -> ModeState:
        with self._lock:
            self._current_event_id = None
            self._pending_attempt_started_at = None
            return self._machine.reset_to_user()

    def cancel_pending_admin_attempt(
        self,
        expected_event_id: str | None = None,
    ) -> tuple[bool, str | None]:
        with self._lock:
            if self._machine.state is not ModeState.ADMIN_PENDING:
                return False, None
            event_id = self._current_event_id
            if expected_event_id is not None and expected_event_id != event_id:
                return False, None
            self._current_event_id = None
            self._pending_attempt_started_at = None
            self._machine.reset_to_user()
            return True, event_id

    def expire_pending_admin_attempt(
        self,
        timeout_seconds: float,
        *,
        now_monotonic: float | None = None,
    ) -> tuple[bool, str | None]:
        with self._lock:
            started_at = self._pending_attempt_started_at
            if self._machine.state is not ModeState.ADMIN_PENDING or started_at is None:
                return False, None
            now = time.monotonic() if now_monotonic is None else now_monotonic
            if now - started_at < timeout_seconds:
                return False, None
            event_id = self._current_event_id
            self._current_event_id = None
            self._pending_attempt_started_at = None
            self._machine.reset_to_user()
            return True, event_id

    def expire_admin(self) -> ModeState:
        with self._lock:
            self._admin_session = None
            return self._machine.expire()

    def logout_admin(self) -> ModeState:
        with self._lock:
            self._admin_session = None
            return self._machine.logout()

    def reset_to_user(self) -> ModeState:
        with self._lock:
            self._admin_session = None
            self._current_event_id = None
            self._pending_attempt_started_at = None
            return self._machine.reset_to_user()


# ---------------------------------------------------------------------------
# Legacy helper kept for existing tests
# ---------------------------------------------------------------------------

def select_mode(selection: AgentMode | None, timeout: float) -> AgentMode:
    """Return student mode unless an explicit selection is provided."""
    if selection is None:
        return AgentMode.STUDENT
    return selection
