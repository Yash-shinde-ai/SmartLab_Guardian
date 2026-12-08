from datetime import datetime, timezone
import logging
import threading
from time import monotonic
from typing import Callable
from uuid import uuid4

from .config import AgentConfig
from .decision import Decision, DecisionResult
from .shutdown_provider import MockShutdownProvider, ShutdownProvider, WindowsShutdownProvider


logger = logging.getLogger(__name__)


class ShutdownState:
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    CANDIDATE = "CANDIDATE"
    WARNING = "WARNING"
    COUNTDOWN = "COUNTDOWN"
    CANCELLED = "CANCELLED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ShutdownController:
    def __init__(
        self, config: AgentConfig, client=None, provider: ShutdownProvider | None = None, *,
        device_session_id: str | None = None, clock: Callable[[], float] = monotonic,
    ) -> None:
        self.config = config
        self.client = client
        self.device_session_id = device_session_id
        self.provider = provider or (WindowsShutdownProvider() if config.shutdown_execution_enabled else MockShutdownProvider())
        self._clock = clock
        self._lock = threading.RLock()
        self._reset()

    def _reset(self) -> None:
        self.state = ShutdownState.NOT_ELIGIBLE
        self.event_id: str | None = None
        self.candidate_at: datetime | None = None
        self._deadline = 0.0
        self._warning_visible = False
        self.reason = ""
        self.policy_id: str | None = None
        self.policy_version: int | None = None

    def _report(self, state: str, cancellation_reason: str | None = None) -> bool:
        if self.client is None or self.event_id is None or self.candidate_at is None:
            return False
        return self.client.send_shutdown_event({
            "event_id": self.event_id, "device_id": self.config.device_id,
            "device_session_id": self.device_session_id, "candidate_at": self.candidate_at.isoformat(),
            "status": state, "reason": self.reason, "policy_id": self.policy_id,
            "policy_version": self.policy_version, "cancellation_reason": cancellation_reason,
        })

    def status(self) -> dict:
        with self._lock:
            return {
                "status": self.state,
                "event_id": self.event_id,
                "remaining_seconds": max(0, int(self._deadline - self._clock() + 0.999)),
                "simulated": not self.config.shutdown_execution_enabled,
            }

    def warning_visible(self, event_id: str) -> None:
        with self._lock:
            if self.state == ShutdownState.COUNTDOWN and self.event_id == event_id:
                self._warning_visible = True

    def update(
        self, decision: DecisionResult, *, warning_seconds: int | None = None,
        final_check: Callable[[], bool] | None = None,
    ) -> None:
        with self._lock:
            if not self.config.shutdown_enabled:
                return
            eligible = decision.decision == Decision.SHUTDOWN_CANDIDATE
            if self.state in {ShutdownState.COMPLETED, ShutdownState.FAILED}:
                if not eligible:
                    self._reset()
                return
            if not eligible:
                self.cancel("SAFETY_CHECK_FAILED")
                return
            if self.state == ShutdownState.NOT_ELIGIBLE:
                self.event_id = str(uuid4())
                self.candidate_at = datetime.now(timezone.utc)
                self.reason = ",".join(decision.reasons) or "UNKNOWN"
                self.policy_id, self.policy_version = decision.policy_id, decision.policy_version
                if self._report(ShutdownState.CANDIDATE):
                    self.state = ShutdownState.CANDIDATE
                else:
                    self._reset()
                return
            if (decision.policy_id, decision.policy_version) != (self.policy_id, self.policy_version):
                self.cancel("POLICY_CHANGED")
                return
            if self.state == ShutdownState.CANDIDATE:
                if not self._report(ShutdownState.COUNTDOWN):
                    self.cancel("BACKEND_CONFIRMATION_FAILED")
                    return
                duration = max(self.config.shutdown_warning_seconds, warning_seconds or 0)
                self._deadline = self._clock() + duration
                self.state = ShutdownState.COUNTDOWN
                return
            if self.state != ShutdownState.COUNTDOWN or self._clock() < self._deadline:
                return
            if self.config.shutdown_execution_enabled and (not self._warning_visible or final_check is None):
                self.cancel("VISIBLE_WARNING_REQUIRED")
                return
            if final_check is not None and not final_check():
                self.cancel("FINAL_SAFETY_CHECK_FAILED")
                return
            if not self._report(ShutdownState.EXECUTING):
                self.cancel("BACKEND_CONFIRMATION_FAILED")
                return
            self.state = ShutdownState.EXECUTING
            success = False
            if final_check is None or final_check():
                try:
                    success = self.provider.request_shutdown()
                except Exception:
                    logger.exception("Shutdown provider failed")
            self.state = ShutdownState.COMPLETED if success else ShutdownState.FAILED
            self._report(self.state)

    def cancel(self, reason: str = "SYSTEM_ERROR", event_id: str | None = None) -> bool:
        with self._lock:
            if event_id is not None and event_id != self.event_id:
                return False
            if self.state not in {ShutdownState.CANDIDATE, ShutdownState.WARNING, ShutdownState.COUNTDOWN}:
                return False
            self._report(ShutdownState.CANCELLED, reason)
            self._reset()
            return True
