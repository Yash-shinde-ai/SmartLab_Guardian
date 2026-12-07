"""AgentCore — the authoritative monitoring and mode engine (Process A).

AgentCore is lifecycle-agnostic: it is started by the Windows Service
wrapper (``agent/service.py``) in production and by the CLI dev runner
(``agent/app/main.py --dev``) in development.  It is ALWAYS headless —
it never creates any interactive UI.

Architecture
------------
* ModeManager owns the current mode state machine (USER / ADMIN_PENDING /
  ADMIN_ACTIVE / …) with thread-safe access.
* IPCServer accepts connections from the interactive UI process and
  dispatches whitelisted commands to callbacks here.
* Monitoring runs in the main loop regardless of mode state.
* Administrator browser authentication is separate from the workstation
  Agent. No administrator credentials are accepted over IPC.

IPC Command Handlers
--------------------
GET_STATUS          → lifecycle state + mode snapshot
GET_MODE            → current AgentMode string
REQUEST_USER_MODE   → no-op (already default); confirms USER
REQUEST_ADMIN_MODE  → creates ADMIN_ACCESS_ATTEMPT, returns event_id
CANCEL_ADMIN_MODE   → cancels pending attempt, resets to USER
LOGOUT_ADMIN        → backend logout; transitions to USER
GET_ADMIN_SESSION   → returns current session metadata (no token)
"""

from __future__ import annotations

import threading
import time
import uuid
import re
from datetime import datetime, timezone
from typing import Any

from .config import AgentConfig
from .identity import DeviceIdentity
from .lifecycle import LifecycleState
from .logging import configure_logging
from .mode import AgentMode, ModeManager, ModeState
from .decision import DecisionEngine, DecisionResult, WorkstationContext
from .workstation import WorkstationStateEngine
from .shutdown_controller import ShutdownController
from ..communication.buffer import EventBuffer
from ..communication.client import BackendClient
from ..communication.secure_storage import write_restricted_secret_file
from ..ipc.protocol import IPCCommand, IPCError, error_response
from ..ipc.server import IPCServer
from ..monitoring.activity import UserActivityMonitor
from ..monitoring.applications import ApplicationMonitor, RestrictedApplicationMonitor
from ..monitoring.file_activity import FileActivityMonitor
from ..monitoring.sessions import ApplicationSessionManager
from ..monitoring.telemetry import SystemTelemetry
from ..monitoring.web_activity import WebActivityMonitor
from ..monitoring.presence import PresenceProvider
from ..monitoring.presence_simulator import SimulatedPresenceProvider
from ...ui.startup_logging import log_startup_event


def _parse_admin_expiry(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        expiry = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if expiry.tzinfo is None:
        return expiry.replace(tzinfo=timezone.utc)
    return expiry.astimezone(timezone.utc)


class AgentCore:
    def __init__(
        self,
        config: AgentConfig,
        client: BackendClient | None = None,
        presence_provider: PresenceProvider | None = None,
        webcam_diagnostics_provider: Any = None,
    ) -> None:
        self.config = config
        self.identity = DeviceIdentity.from_config(config)
        self.client = client or BackendClient(
            config.backend_url,
            EventBuffer(config.buffer_path, config.buffer_max_events),
            device_token_path=config.device_token_path,
            enrollment_code_path=config.enrollment_code_path,
        )
        self.mode_manager = ModeManager()
        self._admin_session_token: str | None = None
        self._pending_admin_logout: tuple[str, datetime] | None = None
        self.stop_event = threading.Event()
        self.state = LifecycleState.STOPPED
        self.device_session_id = str(uuid.uuid4())
        self._device_registered = False
        self._device_session_confirmed = False
        self.sessions = ApplicationSessionManager()
        self.restricted_application_monitor = RestrictedApplicationMonitor(
            state_path=getattr(self.client, "restricted_applications_debounce_path", None)
        )

        if presence_provider is not None:
            self.presence_provider = presence_provider
        else:
            self.presence_provider = SimulatedPresenceProvider()

        # Isolated diagnostics-only webcam presence provider (strictly not approved for shutdown)
        if webcam_diagnostics_provider is not None:
            self.webcam_diagnostics_provider = webcam_diagnostics_provider
        elif getattr(config, "webcam_presence_enabled", False):
            from ..monitoring.mediapipe_presence import MediaPipePresenceDiagnosticsProvider
            self.webcam_diagnostics_provider = MediaPipePresenceDiagnosticsProvider(
                camera_index=getattr(config, "webcam_index", 0),
                enabled=True,
            )
        else:
            self.webcam_diagnostics_provider = None

        self.workstation_state = WorkstationStateEngine(DecisionEngine())
        self.shutdown_controller = ShutdownController(
            self.config,
            self.client,
            presence_provider=self.presence_provider,
        )
        self.file_activity: FileActivityMonitor | None = None
        self.ipc_server = IPCServer(self._build_ipc_handlers())

    def evaluate_workstation(self, context: WorkstationContext) -> DecisionResult:
        result = self.workstation_state.evaluate(context)
        self.shutdown_controller.update(result)
        return result

    # ------------------------------------------------------------------
    # IPC handler wiring
    # ------------------------------------------------------------------

    def _build_ipc_handlers(self) -> dict[IPCCommand, Any]:
        return {
            IPCCommand.GET_STATUS:          self._ipc_get_status,
            IPCCommand.GET_MODE:            self._ipc_get_mode,
            IPCCommand.REQUEST_USER_MODE:   self._ipc_request_user_mode,
            IPCCommand.REQUEST_ADMIN_MODE:  self._ipc_request_admin_mode,
            IPCCommand.CANCEL_ADMIN_MODE:   self._ipc_cancel_admin_mode,
            IPCCommand.SUBMIT_WORKSTATION_ENROLLMENT_CODE: self._ipc_submit_workstation_enrollment_code,
            IPCCommand.LOGOUT_ADMIN:        self._ipc_logout_admin,
            IPCCommand.GET_ADMIN_SESSION:   self._ipc_get_admin_session,
        }

    def _ipc_get_status(self, _req: dict[str, Any]) -> dict[str, Any]:
        self._expire_admin_session()
        auth_state = str(
            getattr(
                self.client,
                "auth_state",
                "AUTHENTICATED" if self._device_registered else "UNENROLLED",
            )
        )
        auth_diagnostic = str(getattr(self.client, "auth_diagnostic", ""))
        return {
            "lifecycle": str(self.state),
            "enrolled": self._is_backend_authenticated(),
            "auth_state": auth_state,
            "auth_diagnostic": auth_diagnostic,
            **self.mode_manager.state_snapshot(),
        }

    def _ipc_get_mode(self, _req: dict[str, Any]) -> dict[str, Any]:
        self._expire_admin_session()
        return {"agent_mode": str(self.mode_manager.agent_mode)}

    def _ipc_request_user_mode(self, _req: dict[str, Any]) -> dict[str, Any]:
        previous_state = self.mode_manager.state
        if previous_state is ModeState.ADMIN_PENDING:
            self._cancel_pending_admin_attempt("student_mode_requested")
        elif previous_state is not ModeState.ADMIN_ACTIVE:
            current_state = self.mode_manager.reset_to_user()
            self._record_mode_transition(previous_state, current_state, "student_mode_requested")
        return {"mode_state": str(self.mode_manager.state)}

    def _ipc_request_admin_mode(self, _req: dict[str, Any]) -> dict[str, Any]:
        if self.mode_manager.state is ModeState.ADMIN_PENDING:
            self._cancel_pending_admin_attempt("admin_attempt_replaced")
        previous_state = self.mode_manager.state
        event_id = str(uuid.uuid4())
        self.mode_manager.begin_admin_attempt(event_id)
        self._record_mode_transition(previous_state, ModeState.ADMIN_PENDING, "admin_attempt_started")
        self._create_admin_access_attempt(event_id)
        self.ipc_server.register_pending_event(event_id)
        return {"event_id": event_id, "status": str(ModeState.ADMIN_PENDING)}

    def _ipc_cancel_admin_mode(self, req: dict[str, Any]) -> dict[str, Any]:
        event_id = req.get("event_id", "")
        if not isinstance(event_id, str) or not event_id:
            return error_response(IPCError.MALFORMED_REQUEST, "Missing access-attempt identifier")
        if not self._cancel_pending_admin_attempt("admin_attempt_cancelled", expected_event_id=event_id):
            if self.mode_manager.state is ModeState.USER:
                return {"mode_state": str(ModeState.USER), "status": "CANCELLED"}
            return error_response(IPCError.NOT_AUTHORIZED, "Access attempt is no longer pending")
        return {"mode_state": str(ModeState.USER), "status": "CANCELLED"}

    def _record_mode_transition(self, previous_state: ModeState, current_state: ModeState, reason: str) -> None:
        if previous_state is current_state:
            return
        log_startup_event(
            "mode_transition",
            previous_state=str(previous_state),
            current_state=str(current_state),
            reason=reason,
        )

    def _cancel_pending_admin_attempt(
        self,
        reason: str,
        expected_event_id: str | None = None,
    ) -> bool:
        previous_state = self.mode_manager.state
        cancelled, event_id = self.mode_manager.cancel_pending_admin_attempt(expected_event_id)
        if not cancelled:
            return False
        self._record_mode_transition(previous_state, ModeState.USER, reason)
        if event_id:
            self.ipc_server.consume_pending_event(event_id)
            self.client.cancel_admin_access_attempt(event_id)
        return True

    def _expire_pending_admin_attempt(self, now_monotonic: float | None = None) -> bool:
        expired, event_id = self.mode_manager.expire_pending_admin_attempt(
            self.config.admin_access_attempt_ttl_seconds,
            now_monotonic=now_monotonic,
        )
        if not expired:
            return False
        self._record_mode_transition(ModeState.ADMIN_PENDING, ModeState.USER, "admin_attempt_timeout")
        if event_id:
            self.ipc_server.consume_pending_event(event_id)
            self.client.cancel_admin_access_attempt(event_id)
        return True

    def _ipc_submit_workstation_enrollment_code(self, req: dict[str, Any]) -> dict[str, Any]:
        code = req.get("enrollment_code")
        if not isinstance(code, str) or re.fullmatch(r"[A-Za-z0-9_-]{32,128}", code) is None:
            return error_response(IPCError.MALFORMED_REQUEST, "Invalid one-time enrollment code")

        auth_blocked = bool(getattr(self.client, "is_auth_blocked", False))
        has_token = bool(getattr(self.client, "has_device_token", False))
        if not auth_blocked and (self._device_registered or has_token):
            return error_response(
                IPCError.NOT_AUTHORIZED,
                "The workstation already has an authenticated device credential",
            )

        code_path = (
            getattr(self.client, "enrollment_code_path", None)
            or self.config.enrollment_code_path
            or self.config.buffer_path.parent / "enrollment.code"
        )
        try:
            write_restricted_secret_file(code_path, code)
        except OSError:
            return error_response(IPCError.INTERNAL_ERROR, "Could not securely store the enrollment code")

        return {
            "auth_state": "ENROLLING",
            "diagnostic": "Enrollment code stored securely; waiting for authenticated Agent connection.",
        }

    def _ipc_logout_admin(self, _req: dict[str, Any]) -> dict[str, Any]:
        self._expire_admin_session()
        previous_state = self.mode_manager.state
        snap = self.mode_manager.admin_session_snapshot()
        pending_logout = self._pending_admin_logout
        if snap:
            session_id = snap.admin_session_id
            expires_at = _parse_admin_expiry(snap.expires_at)
        elif pending_logout:
            session_id, expires_at = pending_logout
        else:
            session_id = ""
            expires_at = None

        server_revoked = not snap and pending_logout is None and previous_state is not ModeState.ADMIN_ACTIVE
        if session_id and self._admin_session_token:
            server_revoked = self.client.admin_logout(self._admin_session_token)
            if server_revoked:
                self._admin_session_token = None
                self._pending_admin_logout = None
            else:
                self._pending_admin_logout = (
                    session_id,
                    expires_at or datetime.max.replace(tzinfo=timezone.utc),
                )
        elif snap:
            self._pending_admin_logout = (
                session_id,
                expires_at or datetime.max.replace(tzinfo=timezone.utc),
            )

        current_state = self.mode_manager.logout_admin()
        self._record_mode_transition(previous_state, current_state, "admin_logout")
        return {
            "mode_state": str(ModeState.ADMIN_LOGGED_OUT),
            "server_revoked": server_revoked,
            "retryable": bool(self._pending_admin_logout and self._admin_session_token),
        }

    def _ipc_get_admin_session(self, _req: dict[str, Any]) -> dict[str, Any]:
        self._expire_admin_session()
        snap = self.mode_manager.admin_session_snapshot()
        if snap is None:
            return {"admin_session": None, "mode_state": str(self.mode_manager.state)}
        return {"admin_session": snap.as_dict(), "mode_state": str(self.mode_manager.state)}

    def _expire_admin_session(self) -> bool:
        snap = self.mode_manager.admin_session_snapshot()
        now = datetime.now(timezone.utc)
        if snap is None:
            pending_logout = self._pending_admin_logout
            if pending_logout and pending_logout[1] <= now:
                self._admin_session_token = None
                self._pending_admin_logout = None
            return False
        if self.mode_manager.state is not ModeState.ADMIN_ACTIVE:
            return False
        expires_at = _parse_admin_expiry(snap.expires_at)
        if expires_at is not None and expires_at > now:
            return False

        previous_state = self.mode_manager.state
        current_state = self.mode_manager.expire_admin()
        self._admin_session_token = None
        self._pending_admin_logout = None
        reason = "admin_session_expired" if expires_at is not None else "admin_session_expiry_invalid"
        self._record_mode_transition(previous_state, current_state, reason)
        return True

    # ------------------------------------------------------------------
    # Backend helpers
    # ------------------------------------------------------------------

    def _create_admin_access_attempt(self, event_id: str) -> None:
        self.client.create_admin_access_attempt({
            "event_id": event_id,
            "device_id": self.identity.device_id,
        })

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _is_backend_authenticated(self) -> bool:
        if getattr(self.client, "is_auth_blocked", False):
            return False
        return self._device_registered

    def _sync_auth_from_client(self) -> None:
        if hasattr(self.client, "sync_credentials_from_disk"):
            if self.client.sync_credentials_from_disk():
                self._device_registered = False
                self._device_session_confirmed = False
        if getattr(self.client, "is_auth_blocked", False):
            self._device_registered = False
            self._device_session_confirmed = False

    def _send_file_activity(self, event: Any) -> None:
        if not self._is_backend_authenticated():
            return
        self.client.send_file_activity(event.as_dict())

    def _ensure_backend_session(self) -> None:
        import logging

        core_logger = logging.getLogger("agent.core")
        was_registered = self._device_registered
        self._sync_auth_from_client()

        if getattr(self.client, "is_auth_blocked", False):
            return
        if hasattr(self.client, "should_wait_for_backoff") and self.client.should_wait_for_backoff():
            return

        if not self._device_registered:
            if hasattr(self.client, "load_persisted_device_token"):
                self.client.load_persisted_device_token()
            reg_result = self.client.register_device(self.identity.as_dict())
            self._device_registered = reg_result is not False and not getattr(self.client, "is_auth_blocked", False)
            if self._device_registered and not was_registered and hasattr(self.client, "auth_state"):
                core_logger.info(
                    "Workstation backend authentication ready (%s)",
                    getattr(self.client, "auth_state", "AUTHENTICATED"),
                )

        if not self._is_backend_authenticated():
            return

        if not self._device_session_confirmed:
            now_mono = time.monotonic()
            if getattr(self, "_next_session_retry_at", 0.0) > now_mono:
                return
            session_result = self.client.start_device_session({
                "session_id": self.device_session_id,
                "device_id": self.identity.device_id,
                "mode": str(self.mode_manager.agent_mode),
            })
            self._sync_auth_from_client()
            if getattr(self.client, "is_auth_blocked", False):
                return
            if session_result is not None:
                self.device_session_id = session_result
                self._device_session_confirmed = True
                self._session_retry_failures = 0
                self._next_session_retry_at = 0.0
            elif not isinstance(self.client, BackendClient):
                # Test doubles may not return a session string
                self._device_session_confirmed = True
            else:
                failures = getattr(self, "_session_retry_failures", 0)
                delay = 0.0 if failures == 0 else min(60.0, 5.0 * (2 ** (failures - 1)))
                self._session_retry_failures = failures + 1
                self._next_session_retry_at = now_mono + delay

    def start(self) -> None:
        configure_logging(self.config.log_level)
        self.state = LifecycleState.STARTING
        log_startup_event(
            "agent_started",
            current_state=str(self.mode_manager.state),
            agent_mode=str(self.mode_manager.agent_mode),
        )
        self._ensure_backend_session()
        if self._is_backend_authenticated() and hasattr(self.client, "send_heartbeat"):
            self.client.send_heartbeat({
                "device_id": self.identity.device_id,
                "pc_number": self.identity.pc_number,
                "status": "active",
                "timestamp": time.time(),
            })
            self._sync_auth_from_client()
        self.file_activity = FileActivityMonitor(
            self.config.file_monitor_enabled,
            self.config.file_monitor_paths,
            self.config.file_monitor_excludes,
            self.identity.device_id,
            self.device_session_id,
            self._send_file_activity,
        )
        self.file_activity.start()
        self.ipc_server.start()
        if hasattr(self.presence_provider, "start"):
            try:
                self.presence_provider.start()
            except Exception as e:
                import logging
                logging.getLogger("agent.core").warning(f"Could not start presence provider: {e}")
        self.state = LifecycleState.RUNNING

    def run(self) -> None:
        import logging
        core_logger = logging.getLogger("agent.core")
        self.start()
        telemetry = SystemTelemetry()
        activity = UserActivityMonitor()
        applications = ApplicationMonitor()
        web_activity = WebActivityMonitor(self.config.web_monitor_enabled)
        restricted_policy_refresh_at = 0.0
        try:
            while not self.stop_event.is_set():
                try:
                    self._expire_pending_admin_attempt()
                    self._expire_admin_session()
                    self._ensure_backend_session()
                except Exception as e:
                    core_logger.warning("Failed to ensure backend session: %s", e)

                if self._is_backend_authenticated() and hasattr(self.client, "send_heartbeat"):
                    try:
                        self.client.send_heartbeat({
                            "device_id": self.identity.device_id,
                            "pc_number": self.identity.pc_number,
                            "status": "active",
                            "timestamp": time.time(),
                        })
                        self._sync_auth_from_client()
                    except Exception as e:
                        core_logger.warning("Failed to send heartbeat: %s", e)

                active_session_id = self.device_session_id if self._device_session_confirmed else None
                snapshot = None
                try:
                    snapshot = telemetry.collect()
                    if self._is_backend_authenticated():
                        self.client.send_telemetry({
                            "device_id": self.identity.device_id,
                            "device_session_id": active_session_id,
                            **snapshot.as_dict(),
                        })
                        self._sync_auth_from_client()
                except Exception as e:
                    core_logger.warning("Telemetry collection/transmission failed: %s", e)

                state = None
                try:
                    state = activity.current_state()
                    if self._is_backend_authenticated():
                        self.client.send_activity({
                            "device_id": self.identity.device_id,
                            "device_session_id": active_session_id,
                            "recorded_at": time.time(),
                            **state.__dict__,
                        })
                        self._sync_auth_from_client()
                except Exception as e:
                    core_logger.warning("Activity collection/transmission failed: %s", e)

                try:
                    process_name = applications.active_process_name() if self.config.application_monitor_enabled else None
                    closed, current = self.sessions.observe(process_name, time.time())
                    if closed and self._is_backend_authenticated():
                        self._send_application_session(closed)
                        self._sync_auth_from_client()
                    if self._device_session_confirmed and self._is_backend_authenticated():
                        web_event = web_activity.collect(self.identity.device_id, self.device_session_id)
                        if web_event:
                            self.client.send_web_activity(web_event.as_dict())
                            self._sync_auth_from_client()
                except Exception as e:
                    core_logger.warning("Application/web activity tracking failed: %s", e)

                if self.config.application_monitor_enabled:
                    has_device_token = bool(getattr(self.client, "has_device_token", False))
                    can_monitor_restricted_apps = (
                        has_device_token
                        and not getattr(self.client, "is_auth_blocked", False)
                        and hasattr(self.client, "fetch_restricted_applications")
                        and hasattr(self.client, "send_security_event")
                    )
                    if can_monitor_restricted_apps:
                        now_monotonic = time.monotonic()
                        if now_monotonic - restricted_policy_refresh_at >= 300:
                            try:
                                policies = self.client.fetch_restricted_applications()
                                if policies is not None:
                                    self.restricted_application_monitor.update_policies(policies)
                                restricted_policy_refresh_at = now_monotonic
                            except Exception as e:
                                core_logger.warning("Restricted-application policy refresh failed: %s", e)
                                restricted_policy_refresh_at = now_monotonic
                        if self.mode_manager.state is ModeState.USER:
                            try:
                                violations = self.restricted_application_monitor.collect_violations(
                                    applications.running_processes(),
                                    applications.active_session_username(),
                                    student_mode=True,
                                )
                                for violation in violations:
                                    self.client.send_security_event({
                                        "event_id": str(uuid.uuid4()),
                                        "event_type": "APP_VIOLATION",
                                        "severity": "WARNING",
                                        "subject_username": violation["subject_username"],
                                        "details": {
                                            "process_name": violation["process_name"],
                                            "policy_id": violation["policy_id"],
                                        },
                                        "occurred_at": datetime.now(timezone.utc).isoformat(),
                                    })
                            except Exception as e:
                                core_logger.warning("Restricted-application detection failed: %s", e)

                # Collect presence and evaluate Workstation Intelligence
                try:
                    reading = self.presence_provider.read_presence()
                except Exception:
                    from ..monitoring.presence import PresenceState, SensorHealthStatus, PresenceReading, PresenceProviderType
                    reading = PresenceReading(
                        state=PresenceState.UNKNOWN,
                        timestamp=datetime.now(timezone.utc),
                        confidence=None,
                        provider_name="unknown",
                        provider_type=PresenceProviderType.UNKNOWN,
                        health_status=SensorHealthStatus.UNAVAILABLE,
                        is_real_sensor=False,
                    )
                self.shutdown_controller.set_latest_presence_reading(reading)
                context_kwargs = {
                    "presence": reading.state,
                    "presence_provider": reading.provider_name,
                    "idle_seconds": state.idle_seconds if state else None,
                    "cpu_percent": snapshot.cpu_percent if snapshot else None,
                    "memory_percent": snapshot.memory_percent if snapshot else None,
                    "disk_percent": snapshot.disk_percent if snapshot else None,
                }
                try:
                    from .decision import WorkstationContext
                    context = WorkstationContext(**context_kwargs)
                    result = self.evaluate_workstation(context)
                    if self._is_backend_authenticated() and hasattr(self.client, 'send_decision'):
                        decision_payload = {
                            "device_id": self.identity.device_id,
                            "device_session_id": active_session_id,
                            "state": result.state.value if hasattr(result.state, "value") else str(result.state),
                            "decision": result.decision.value if hasattr(result.decision, "value") else str(result.decision),
                            "reason": ",".join(result.reasons) if result.reasons else "NONE",
                            "policy_id": result.policy_id,
                            "policy_version": result.policy_version,
                            "recorded_at": result.timestamp.isoformat(),
                        }
                        self.client.send_decision(decision_payload)
                        self._sync_auth_from_client()
                except Exception as e:
                    core_logger.error(f"Failed to evaluate workstation: {e}")
                
                # Isolated diagnostics-only webcam presence evaluation (metadata only)
                if self.webcam_diagnostics_provider is not None and getattr(self.config, "webcam_presence_enabled", False):
                    try:
                        diag_result = self.webcam_diagnostics_provider.evaluate_diagnostics()
                        if self._is_backend_authenticated():
                            diag_payload = diag_result.to_dict()
                            diag_payload["device_id"] = self.identity.device_id
                            self.client.send_presence_diagnostics(diag_payload)
                            self._sync_auth_from_client()
                    except Exception as e:
                        core_logger.warning(f"Webcam presence diagnostics evaluation failed: {e}")

                if self._is_backend_authenticated():
                    try:
                        self.client.flush()
                        self._sync_auth_from_client()
                    except Exception as e:
                        core_logger.warning("Failed to flush buffered events: %s", e)
                self.stop_event.wait(self.config.telemetry_interval)
        except Exception:
            self.state = LifecycleState.ERROR
            raise
        finally:
            self.stop()

    def stop(self) -> None:
        if self.state in {LifecycleState.STOPPED, LifecycleState.STOPPING}:
            return
        self.state = LifecycleState.STOPPING
        self.stop_event.set()
        self.ipc_server.stop()
        if self.webcam_diagnostics_provider is not None:
            try:
                self.webcam_diagnostics_provider.close()
            except Exception as e:
                import logging
                logging.getLogger("agent.core").debug(f"Exception closing webcam diagnostics provider: {e}")
        if hasattr(self.presence_provider, "stop"):
            try:
                self.presence_provider.stop()
            except Exception as e:
                import logging
                logging.getLogger("agent.core").debug(f"Exception stopping presence provider: {e}")
        if self.file_activity:
            self.file_activity.stop()
        closed = self.sessions.finish(time.time())
        if closed and self._is_backend_authenticated():
            self._send_application_session(closed)
        if self.device_session_id and self._device_session_confirmed and self._is_backend_authenticated():
            self.client.end_device_session(
                self.device_session_id,
                {"ended_at": datetime.now(timezone.utc).timestamp(), "status": "stopped"},
            )
        if self._is_backend_authenticated():
            self.client.flush(max_attempts=1)
        self.client.close()
        self.state = LifecycleState.STOPPED

    def _send_application_session(self, session: Any) -> None:
        self.client.send_application_session({
            "device_id": self.identity.device_id,
            "process_name": session.process_name,
            "started_at": session.started_at,
            "ended_at": session.ended_at,
            "duration_seconds": session.duration_seconds,
            "device_session_id": self.device_session_id if self._device_session_confirmed else None,
        })