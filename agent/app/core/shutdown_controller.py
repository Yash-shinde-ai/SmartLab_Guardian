from datetime import datetime, timezone
import logging
import threading
import uuid
from typing import Callable, Optional

from .config import AgentConfig
from .shutdown_provider import ShutdownProvider, MockShutdownProvider, WindowsShutdownProvider
from .decision import DecisionResult
from ..monitoring.presence import PresenceValidator, BasePresenceProvider, PresenceReading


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
    def __init__(
        self,
        config: AgentConfig,
        client=None,
        provider: Optional[ShutdownProvider] = None,
        final_safety_gate: Optional[Callable[[DecisionResult], tuple[bool, str]]] = None,
        presence_provider: Optional[BasePresenceProvider] = None,
    ):
        self.config = config
        self.client = client
        self.presence_provider = presence_provider
        self._latest_presence_reading: Optional[PresenceReading] = None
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
        self.final_safety_gate = final_safety_gate
        
        if provider:
            self.provider = provider
        else:
            self.provider = WindowsShutdownProvider() if config.shutdown_execution_enabled else MockShutdownProvider()
            
        self._lock = threading.RLock()
        self._voice_thread = None
        self._warning_proc = None

    def set_latest_presence_reading(self, reading: Optional[PresenceReading]) -> None:
        with self._lock:
            self._latest_presence_reading = reading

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
            if hasattr(self.client, "send_shutdown_event"):
                self.client.send_shutdown_event(event)
            elif hasattr(self.client, "post"):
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
                dialog_started = self._show_warning_dialog(self.config.shutdown_warning_seconds)
                if not dialog_started:
                    logger.warning("Visual warning dialog failed to initialize. Aborting shutdown for safety.")
                    self.cancel(reason="WARNING_DIALOG_INITIALIZATION_FAILED")
                    return
                self._post_event()
                
            elif self.state == ShutdownState.COUNTDOWN:
                elapsed = (datetime.now(timezone.utc) - self.countdown_started_at).total_seconds()
                remaining = int(self.config.shutdown_warning_seconds - elapsed)

                # If warning dialog closed or cancelled before countdown finished, abort shutdown
                if self._warning_proc and self._warning_proc.poll() is not None:
                    exit_code = self._warning_proc.poll()
                    if remaining > 0 or exit_code != 0:
                        logger.info(f"Warning dialog closed/cancelled (exit_code={exit_code}, remaining={remaining}s). Aborting shutdown.")
                        self.cancel(reason="USER_CANCELLED_OR_WINDOW_CLOSED")
                        return

                # Stale telemetry check during countdown
                if decision.timestamp:
                    now = datetime.now(timezone.utc)
                    max_stale_seconds = max(30.0, float(self.config.telemetry_interval) * 4)
                    if (now - decision.timestamp).total_seconds() > max_stale_seconds:
                        logger.warning("Telemetry became stale during countdown. Aborting shutdown.")
                        self.cancel(reason="STALE_TELEMETRY")
                        return
                
                if remaining <= 0:
                    # Final safety gate recheck immediately before invoking shutdown provider
                    passed, reason = self._evaluate_final_safety_gate(decision)
                    if not passed:
                        logger.warning(f"Final safety gate rejected shutdown: {reason}. Aborting shutdown sequence.")
                        self.cancel(reason=f"FINAL_SAFETY_GATE_FAILED:{reason}")
                        return

                    self._close_warning_dialog()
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
                            

    def _evaluate_final_safety_gate(self, decision: DecisionResult) -> tuple[bool, str]:
        """Final safety gate executed immediately prior to invoking the shutdown provider.
        
        Requires:
        - Confirmed ABSENT room presence from a validated real sensor (never UNKNOWN, missing, or SIMULATED).
        - Telemetry must be sufficiently fresh (not stale).
        - Re-evaluation of decision: must be SHUTDOWN_CANDIDATE and LIKELY_UNUSED.
        - No protected or unknown workload.
        - No active keep-on override.
        - Schedule must permit shutdown (POST_SCHEDULE or NO_SCHEDULE).
        - No recent user activity (idle_seconds >= threshold).
        - If any check fails or raises an exception, fails safely and returns (False, reason).
        """
        try:
            # 1. Custom safety gate callback if injected
            if self.final_safety_gate:
                passed, reason = self.final_safety_gate(decision)
                if not passed:
                    return False, reason

            # 2. Decision and State Re-evaluation
            if decision.decision != "SHUTDOWN_CANDIDATE" or decision.state != "LIKELY_UNUSED":
                return False, f"DECISION_NOT_ELIGIBLE:{decision.decision}"

            # 3. Telemetry Freshness Validation
            now = datetime.now(timezone.utc)
            max_stale_seconds = max(30.0, float(self.config.telemetry_interval) * 4)
            if not decision.timestamp:
                return False, "MISSING_TELEMETRY_TIMESTAMP"
            age = (now - decision.timestamp).total_seconds()
            if age > max_stale_seconds or age < -5.0:
                return False, f"STALE_TELEMETRY:{int(age)}s"

            signals = decision.signals or {}

            # 4. Require confirmed ABSENT room presence from an approved, healthy real sensor
            # Reject UNKNOWN, PRESENT, stale, missing, simulated, or invalid presence data
            presence = signals.get("presence")
            if presence != "ABSENT":
                return False, f"PRESENCE_NOT_ABSENT:{presence}"

            # Must have an approved presence provider instance attached
            if self.presence_provider is None:
                return False, "PRESENCE_VALIDATION_FAILED:NO_PRESENCE_PROVIDER_ATTACHED"

            auth_ok, auth_reason = PresenceValidator.validate_provider_authorization(
                self.presence_provider,
                self._latest_presence_reading,
            )
            if not auth_ok:
                return False, f"PRESENCE_VALIDATION_FAILED:{auth_reason}"

            # 5. Workload Check
            workload = str(signals.get("workload") or "").upper()
            if workload in {"ACTIVE_WORKLOAD", "BACKGROUND_WORKLOAD", "UNKNOWN_WORKLOAD"} or (
                workload and workload not in {"NO_SIGNIFICANT_WORKLOAD", "NO_WORKLOAD", "NONE"}
            ):
                return False, f"PROTECTED_OR_UNKNOWN_WORKLOAD:{workload}"

            # 6. Keep-on Override Check
            override = str(signals.get("override") or "").upper()
            if override in {"KEEP_ON", "ADMIN_OVERRIDE", "LOCK"} or "ADMIN_OVERRIDE" in decision.reasons or (
                override and override not in {"NONE", "OFF", "DISABLED"}
            ):
                return False, f"ACTIVE_KEEP_ON_OVERRIDE:{override}"

            # 7. Schedule Check
            schedule = str(signals.get("schedule") or "").upper()
            if schedule in {"ACTIVE_SCHEDULE", "SCHEDULE_UNKNOWN"} or (
                schedule and schedule not in {"POST_SCHEDULE", "NO_SCHEDULE", "AFTER_HOURS"}
            ):
                return False, f"SCHEDULE_FORBIDS_SHUTDOWN:{schedule}"

            # 8. User Activity Check
            idle_seconds = signals.get("idle_seconds")
            if idle_seconds is None:
                return False, "MISSING_IDLE_SECONDS"
            try:
                if float(idle_seconds) < 300.0:
                    return False, f"RECENT_USER_ACTIVITY:{idle_seconds}s"
            except (ValueError, TypeError):
                return False, "INVALID_IDLE_SECONDS"

            # 9. Check warning dialog process: must not have exited abnormally or cancelled
            if self._warning_proc and self._warning_proc.poll() is not None:
                exit_code = self._warning_proc.poll()
                if exit_code != 0:
                    return False, f"WARNING_DIALOG_EXITED_ABNORMALLY:{exit_code}"

            return True, "PASSED"
        except Exception as e:
            logger.error(f"Final safety gate exception: {e}")
            return False, f"SAFETY_GATE_EXCEPTION:{type(e).__name__}"

    def _show_warning_dialog(self, seconds: int) -> bool:
        try:
            import subprocess, sys, pathlib
            project_root = str(pathlib.Path(__file__).parents[3])
            self._warning_proc = subprocess.Popen(
                [sys.executable, "-m", "agent.ui.shutdown_dialog", str(seconds)],
                cwd=project_root,
            )
            return True
        except Exception as e:
            logger.error(f"Could not launch visible warning dialog: {e}")
            self._warning_proc = None
            return False

    def _close_warning_dialog(self):
        if getattr(self, "_warning_proc", None):
            try:
                if self._warning_proc.poll() is None:
                    self._warning_proc.terminate()
            except Exception:
                pass
            self._warning_proc = None

    def cancel(self, reason: str = "SYSTEM_ERROR"):
        with self._lock:
            if self.state in (ShutdownState.CANDIDATE, ShutdownState.WARNING, ShutdownState.COUNTDOWN):
                self._close_warning_dialog()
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
