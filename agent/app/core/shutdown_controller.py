from datetime import datetime, timezone
import logging
import threading
from time import monotonic
from typing import Callable, Optional
from urllib.parse import quote
from uuid import uuid4

from .config import AgentConfig
from .decision import Decision, DecisionResult
from .shutdown_provider import ShutdownProvider, MockShutdownProvider, WindowsShutdownProvider
from ..monitoring.presence import PresenceValidator, BasePresenceProvider, PresenceReading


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


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class ShutdownController:
    def __init__(
        self,
        config: AgentConfig,
        client=None,
        provider: Optional[ShutdownProvider] = None,
        final_safety_gate: Optional[Callable[[DecisionResult], tuple[bool, str]]] = None,
        presence_provider: Optional[BasePresenceProvider] = None,
        *,
        device_session_id: str | None = None,
        clock: Callable[[], float] = monotonic,
        interactive_session: bool = True,
    ) -> None:
        self.config = config
        self.client = client
        self.device_session_id = device_session_id
        self.presence_provider = presence_provider
        self._latest_presence_reading: Optional[PresenceReading] = None
        self.final_safety_gate = final_safety_gate
        self._clock = clock
        self._interactive_session = interactive_session
        self.provider = provider or (
            WindowsShutdownProvider() if config.shutdown_execution_enabled else MockShutdownProvider()
        )
        self._lock = threading.RLock()
        self._voice_thread = None
        self._warning_proc = None
        self._ipc_warning_active = False
        self._reset()

    def _reset(self) -> None:
        self.state = ShutdownState.NOT_ELIGIBLE
        self.event_id: str | None = None
        self.candidate_at: datetime | None = None
        self.warning_started_at: datetime | None = None
        self.countdown_started_at: datetime | None = None
        self.cancelled_at: datetime | None = None
        self.executed_at: datetime | None = None
        self.completed_at: datetime | None = None
        self.cancellation_reason: str | None = None
        self._deadline = 0.0
        self._warning_visible = False
        self._ipc_warning_active = False
        self.reason = ""
        self.policy_id: str | None = None
        self.policy_version: int | None = None

    def set_latest_presence_reading(self, reading: Optional[PresenceReading]) -> None:
        with self._lock:
            self._latest_presence_reading = reading

    def _post_event(self) -> bool:
        if not self.client or not self.event_id:
            return False

        event = {
            "event_id": self.event_id,
            "device_id": self.config.device_id,
            "device_session_id": self.device_session_id,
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
            "cancellation_reason": getattr(self, "cancellation_reason", None),
        }

        try:
            if hasattr(self.client, "send_shutdown_event"):
                result = self.client.send_shutdown_event(event)
                return result is not False
            if hasattr(self.client, "post"):
                result = self.client.post(
                    f"/api/v1/agent/{quote(self.config.device_id, safe='')}/shutdown",
                    json=event,
                )
                return result is not False
        except Exception as e:
            logger.error(f"Failed to post shutdown event: {e}")
            return False
        return False

    def _say_voice(self, message: str) -> None:
        if not self.config.voice_enabled:
            return
        import subprocess

        def speak() -> None:
            try:
                cmd = (
                    "Add-Type -AssemblyName System.Speech; "
                    f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{message}')"
                )
                subprocess.run(["powershell", "-Command", cmd], creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception as e:
                logger.error(f"Voice playback failed: {e}")

        threading.Thread(target=speak, daemon=True).start()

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
                "reason": self.reason,
                "warning_visible": self._warning_visible,
                "simulated": not self.config.shutdown_execution_enabled,
            }

    def warning_visible(self, event_id: str) -> None:
        with self._lock:
            if self.state == ShutdownState.COUNTDOWN and self.event_id == event_id:
                self._warning_visible = True

    def _client_rejection_status(self) -> int | None:
        if self.client is None:
            return None
        code = getattr(self.client, "last_status_code", None)
        if not isinstance(code, int):
            code = getattr(self.client, "_last_status_code", None)
        return code if isinstance(code, int) else None

    def update(
        self,
        decision: DecisionResult,
        *,
        warning_seconds: int | None = None,
        final_check: Callable[[], bool] | None = None,
    ) -> None:
        with self._lock:
            if not self.config.shutdown_enabled:
                return
            if self.state == ShutdownState.EXECUTING:
                return
            eligible = decision.decision == Decision.SHUTDOWN_CANDIDATE
            if self.state in {ShutdownState.COMPLETED, ShutdownState.FAILED}:
                return
            if not eligible:
                if self.state in {ShutdownState.CANDIDATE, ShutdownState.WARNING, ShutdownState.COUNTDOWN}:
                    self.cancel("SAFETY_CHECK_FAILED" if decision.decision == "KEEP_ON" else "CONDITIONS_CHANGED")
                return
            if self.state == ShutdownState.NOT_ELIGIBLE:
                self.state = ShutdownState.CANDIDATE
                self.event_id = str(uuid4())
                self.candidate_at = datetime.now(timezone.utc)
                self.reason = ",".join(decision.reasons) if decision.reasons else "UNKNOWN"
                self.policy_id = decision.policy_id
                self.policy_version = decision.policy_version
                posted = self._post_event()
                status_code = self._client_rejection_status()
                if (
                    self.client is not None
                    and not posted
                    and status_code in {401, 403, 404, 409, 422}
                ):
                    self._reset()
                return

            if (decision.policy_id, decision.policy_version) != (self.policy_id, self.policy_version):
                self.cancel("POLICY_CHANGED")
                return

            duration = (
                max(self.config.shutdown_warning_seconds, warning_seconds or 0)
                if warning_seconds is not None
                else self.config.shutdown_warning_seconds
            )
            if self.state == ShutdownState.CANDIDATE:
                self.state = ShutdownState.WARNING
                self.warning_started_at = datetime.now(timezone.utc)
                self._say_voice(
                    f"This computer appears to be inactive. It will shut down in {duration} seconds. "
                    "Please interact with the computer to cancel shutdown."
                )
                dialog_started = self._show_warning_dialog(duration)
                if not dialog_started:
                    logger.warning("Visual warning dialog failed to initialize. Aborting shutdown for safety.")
                    self.cancel(reason="WARNING_DIALOG_INITIALIZATION_FAILED")
                    return
                self.state = ShutdownState.COUNTDOWN
                self.countdown_started_at = datetime.now(timezone.utc)
                posted = self._post_event()
                status_code = self._client_rejection_status()
                if (
                    self.client is not None
                    and not posted
                    and status_code in {401, 403, 404, 409, 422}
                ):
                    logger.warning("Backend rejected shutdown countdown (status=%s). Aborting shutdown.", status_code)
                    self.cancel(reason="BACKEND_REJECTED_COUNTDOWN")
                    return
                self._deadline = self._clock() + duration
                return

            if self.state == ShutdownState.COUNTDOWN:
                remaining = self._deadline - self._clock()

                # If warning dialog closed or cancelled before countdown finished, abort shutdown
                if self._warning_proc and self._warning_proc.poll() is not None:
                    exit_code = self._warning_proc.poll()
                    if remaining > 0 or exit_code != 0:
                        logger.info(
                            f"Warning dialog closed/cancelled (exit_code={exit_code}, remaining={int(remaining)}s). Aborting shutdown."
                        )
                        self.cancel(reason="USER_CANCELLED_OR_WINDOW_CLOSED")
                        return

                # Stale telemetry check during countdown
                if decision.timestamp:
                    now = datetime.now(timezone.utc)
                    max_stale_seconds = max(30.0, float(self.config.telemetry_interval) * 4)
                    if (now - _as_utc(decision.timestamp)).total_seconds() > max_stale_seconds:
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
                    if final_check is not None and not final_check():
                        self.cancel(reason="FINAL_SAFETY_CHECK_FAILED")
                        return

                    self._close_warning_dialog()
                    self.state = ShutdownState.EXECUTING
                    self.executed_at = datetime.now(timezone.utc)
                    posted = self._post_event()
                    status_code = self._client_rejection_status()
                    explicit_rejection = status_code in {401, 403, 404, 409, 422}
                    if self.client is not None and not posted and (
                        explicit_rejection or self.config.shutdown_execution_enabled
                    ):
                        logger.warning(
                            "Aborting local shutdown because backend did not confirm EXECUTING (status=%s).",
                            status_code,
                        )
                        if explicit_rejection and status_code in {401, 403}:
                            self._reset()
                        else:
                            self.state = ShutdownState.CANCELLED
                            self.cancelled_at = datetime.now(timezone.utc)
                            self.cancellation_reason = (
                                "BACKEND_REJECTED_EXECUTING" if explicit_rejection else "BACKEND_UNREACHABLE_BEFORE_EXECUTION"
                            )
                            self._post_event()
                            self._reset()
                        return
                    success = False
                    try:
                        success = self.provider.request_shutdown()
                    except Exception:
                        logger.exception("Shutdown provider failed")
                    if success:
                        self.state = ShutdownState.COMPLETED
                        self.completed_at = datetime.now(timezone.utc)
                    else:
                        self.state = ShutdownState.FAILED
                    self._post_event()

    def _evaluate_final_safety_gate(self, decision: DecisionResult) -> tuple[bool, str]:
        """Final safety gate executed immediately prior to invoking the shutdown provider."""
        try:
            if self.final_safety_gate:
                passed, reason = self.final_safety_gate(decision)
                if not passed:
                    return False, reason

            if decision.decision != "SHUTDOWN_CANDIDATE" or decision.state != "LIKELY_UNUSED":
                return False, f"DECISION_NOT_ELIGIBLE:{decision.decision}"

            now = datetime.now(timezone.utc)
            max_stale_seconds = max(30.0, float(self.config.telemetry_interval) * 4)
            if not decision.timestamp:
                return False, "MISSING_TELEMETRY_TIMESTAMP"
            age = (now - _as_utc(decision.timestamp)).total_seconds()
            if age > max_stale_seconds or age < -5.0:
                return False, f"STALE_TELEMETRY:{int(age)}s"

            signals = decision.signals or {}

            presence = signals.get("presence")
            if presence != "ABSENT":
                return False, f"PRESENCE_NOT_ABSENT:{presence}"

            if self.presence_provider is None:
                return False, "PRESENCE_VALIDATION_FAILED:NO_PRESENCE_PROVIDER_ATTACHED"

            auth_ok, auth_reason = PresenceValidator.validate_provider_authorization(
                self.presence_provider,
                self._latest_presence_reading,
            )
            if not auth_ok:
                return False, f"PRESENCE_VALIDATION_FAILED:{auth_reason}"

            workload = str(signals.get("workload") or "").upper()
            if workload in {"ACTIVE_WORKLOAD", "BACKGROUND_WORKLOAD", "UNKNOWN_WORKLOAD"} or (
                workload and workload not in {"NO_SIGNIFICANT_WORKLOAD", "NO_WORKLOAD", "NONE"}
            ):
                return False, f"PROTECTED_OR_UNKNOWN_WORKLOAD:{workload}"

            override = str(signals.get("override") or "").upper()
            if override in {"KEEP_ON", "ADMIN_OVERRIDE", "LOCK"} or "ADMIN_OVERRIDE" in decision.reasons or (
                override and override not in {"NONE", "OFF", "DISABLED"}
            ):
                return False, f"ACTIVE_KEEP_ON_OVERRIDE:{override}"

            schedule = str(signals.get("schedule") or "").upper()
            if schedule in {"ACTIVE_SCHEDULE", "SCHEDULE_UNKNOWN"} or (
                schedule and schedule not in {"POST_SCHEDULE", "NO_SCHEDULE", "AFTER_HOURS"}
            ):
                return False, f"SCHEDULE_FORBIDS_SHUTDOWN:{schedule}"

            idle_seconds = signals.get("idle_seconds")
            if idle_seconds is None:
                return False, "MISSING_IDLE_SECONDS"
            try:
                if float(idle_seconds) < 300.0:
                    return False, f"RECENT_USER_ACTIVITY:{idle_seconds}s"
            except (ValueError, TypeError):
                return False, "INVALID_IDLE_SECONDS"

            if self._warning_proc and self._warning_proc.poll() is not None:
                exit_code = self._warning_proc.poll()
                if exit_code != 0:
                    return False, f"WARNING_DIALOG_EXITED_ABNORMALLY:{exit_code}"

            return True, "PASSED"
        except Exception as e:
            logger.error(f"Final safety gate exception: {e}")
            return False, f"SAFETY_GATE_EXCEPTION:{type(e).__name__}"

    def _show_warning_dialog(self, seconds: int) -> bool:
        if not self._interactive_session:
            # Windows Service runs headless in Session 0; interactive UI in the user session polls IPC.
            self._warning_proc = None
            self._ipc_warning_active = True
            logger.info("Published shutdown warning over IPC for interactive user session (%ss).", seconds)
            return True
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

    def _close_warning_dialog(self) -> None:
        if getattr(self, "_warning_proc", None):
            try:
                if self._warning_proc.poll() is None:
                    self._warning_proc.terminate()
            except Exception:
                pass
            self._warning_proc = None

    def cancel(self, reason: str = "SYSTEM_ERROR", event_id: str | None = None) -> bool:
        with self._lock:
            if event_id is not None and event_id != self.event_id:
                return False
            if self.state not in {ShutdownState.CANDIDATE, ShutdownState.WARNING, ShutdownState.COUNTDOWN}:
                return False
            self._close_warning_dialog()
            self.state = ShutdownState.CANCELLED
            self.cancelled_at = datetime.now(timezone.utc)
            self.cancellation_reason = reason
            self._post_event()
            self._reset()
            return True
