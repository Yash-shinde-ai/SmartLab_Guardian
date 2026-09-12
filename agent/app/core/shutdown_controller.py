from datetime import datetime, timezone
import logging
import threading
import uuid
from typing import Callable, Optional

from .config import AgentConfig
from .shutdown_provider import ShutdownProvider, MockShutdownProvider, WindowsShutdownProvider
from .decision import DecisionResult


logger = logging.getLogger("shutdown_controller")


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
    def __init__(self, config: AgentConfig, client=None, provider: Optional[ShutdownProvider] = None):
        self.config = config
        self.client = client
        self.state = ShutdownState.NOT_ELIGIBLE
        self.event_id: Optional[str] = None
        self.candidate_at: Optional[datetime] = None
        self.warning_started_at: Optional[datetime] = None
        self.countdown_started_at: Optional[datetime] = None
        self.cancelled_at: Optional[datetime] = None
        self.executed_at: Optional[datetime] = None
        self.completed_at: Optional[datetime] = None
        self.reason: str = ""
        self.policy_id: Optional[str] = None
        self.policy_version: Optional[int] = None
        
        if provider:
            self.provider = provider
        else:
            self.provider = WindowsShutdownProvider() if config.shutdown_execution_enabled else MockShutdownProvider()
            
        self._lock = threading.RLock()
        self._voice_thread = None

    def _post_event(self) -> None:
        if not self.client or not self.event_id:
            return
        
        event = {
            "event_id": self.event_id,
            "device_id": self.config.device_id,
            "candidate_at": self.candidate_at.isoformat() if self.candidate_at else None,
            "warning_started_at": self.warning_started_at.isoformat() if self.warning_started_at else None,
            "countdown_started_at": self.countdown_started_at.isoformat() if self.countdown_started_at else None,
            "cancelled_at": self.cancelled_at.isoformat() if self.cancelled_at else None,
            "executed_at": self.executed_at.isoformat() if self.executed_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "status": self.state,
            "reason": self.reason,
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "cancellation_reason": getattr(self, "cancellation_reason", None)
        }
        
        try:
            self.client.post("/api/v1/shutdown-events", json=event)
        except Exception as e:
            logger.error(f"Failed to post shutdown event: {e}")

    def _say_voice(self, message: str):
        if not self.config.voice_enabled:
            return
        # Fire-and-forget voice message using powershell
        import subprocess
        def speak():
            try:
                cmd = f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{message}')"
                subprocess.run(["powershell", "-Command", cmd], creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception as e:
                logger.error(f"Voice playback failed: {e}")
                
        threading.Thread(target=speak, daemon=True).start()

    def update(self, decision: DecisionResult) -> None:
        with self._lock:
            if not self.config.shutdown_enabled:
                return

            if self.state in (ShutdownState.EXECUTING, ShutdownState.COMPLETED, ShutdownState.FAILED):
                return

            is_eligible = (decision.decision == "SHUTDOWN_CANDIDATE")
            
            if not is_eligible:
                if self.state in (ShutdownState.CANDIDATE, ShutdownState.WARNING, ShutdownState.COUNTDOWN):
                    self.cancel(reason="SAFETY_CHECK_FAILED" if decision.decision == "KEEP_ON" else "CONDITIONS_CHANGED")
                return

            if self.state == ShutdownState.NOT_ELIGIBLE:
                self.state = ShutdownState.CANDIDATE
                self.event_id = str(uuid.uuid4())
                self.candidate_at = datetime.now(timezone.utc)
                self.reason = ",".join(decision.reasons) if decision.reasons else "UNKNOWN"
                self.policy_id = decision.policy_id
                self.policy_version = decision.policy_version
                self._post_event()
                
            elif self.state == ShutdownState.CANDIDATE:
                self.state = ShutdownState.WARNING
                self.warning_started_at = datetime.now(timezone.utc)
                self.state = ShutdownState.COUNTDOWN
                self.countdown_started_at = datetime.now(timezone.utc)
                self._say_voice(f"This computer appears to be inactive. It will shut down in {self.config.shutdown_warning_seconds} seconds. Please interact with the computer to cancel shutdown.")
                self._post_event()
                
            elif self.state == ShutdownState.COUNTDOWN:
                elapsed = (datetime.now(timezone.utc) - self.countdown_started_at).total_seconds()
                remaining = int(self.config.shutdown_warning_seconds - elapsed)
                
                if remaining <= 0:
                    # Final recheck happens naturally since we just evaluated `decision`
                    self.state = ShutdownState.EXECUTING
                    self.executed_at = datetime.now(timezone.utc)
                    self._post_event()
                    success = self.provider.request_shutdown()
                    if success:
                        self.state = ShutdownState.COMPLETED
                        self.completed_at = datetime.now(timezone.utc)
                    else:
                        self.state = ShutdownState.FAILED
                    self._post_event()
                else:
                    # Optional voice reminders
                    if remaining in [30, 10, 5, 4, 3, 2, 1]:
                        if self.config.voice_enabled:
                            self._say_voice(f"{remaining}")
                            

    def cancel(self, reason: str = "SYSTEM_ERROR"):
        with self._lock:
            if self.state in (ShutdownState.CANDIDATE, ShutdownState.WARNING, ShutdownState.COUNTDOWN):
                self.state = ShutdownState.CANCELLED
                self.cancelled_at = datetime.now(timezone.utc)
                self.cancellation_reason = reason
                self._post_event()
                
                # Reset state so it can be re-evaluated freshly next time
                self.state = ShutdownState.NOT_ELIGIBLE
                self.event_id = None
                self.candidate_at = None
                self.warning_started_at = None
                self.countdown_started_at = None
                self.cancelled_at = None
                self.executed_at = None
                self.completed_at = None
                self.cancellation_reason = None
