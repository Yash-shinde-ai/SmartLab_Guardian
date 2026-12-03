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
* The service is the security authority: every admin activation requires
  a round-trip to the backend; the UI cannot claim admin status directly.

IPC Command Handlers
--------------------
GET_STATUS          → lifecycle state + mode snapshot
GET_MODE            → current AgentMode string
REQUEST_USER_MODE   → no-op (already default); confirms USER
REQUEST_ADMIN_MODE  → creates ADMIN_ACCESS_ATTEMPT, returns event_id
CANCEL_ADMIN_MODE   → cancels pending attempt, resets to USER
SUBMIT_ADMIN_LOGIN  → backend auth; on success transitions to ADMIN_ACTIVE
LOGOUT_ADMIN        → backend logout; transitions to USER
GET_ADMIN_SESSION   → returns current session metadata (no token)
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from .config import AgentConfig
from .identity import DeviceIdentity
from .lifecycle import LifecycleState
from .logging import configure_logging
from .mode import AdminSessionSnapshot, AgentMode, ModeManager, ModeState
from .decision import DecisionEngine, DecisionResult, WorkstationContext
from .workstation import WorkstationStateEngine
from .shutdown_controller import ShutdownController
from ..communication.buffer import EventBuffer
from ..communication.client import BackendClient
from ..ipc.protocol import IPCCommand, IPCError, error_response
from ..ipc.server import IPCServer
from ..monitoring.activity import UserActivityMonitor
from ..monitoring.applications import ApplicationMonitor
from ..monitoring.file_activity import FileActivityMonitor
from ..monitoring.sessions import ApplicationSessionManager
from ..monitoring.telemetry import SystemTelemetry
from ..monitoring.web_activity import WebActivityMonitor
from ..monitoring.presence import PresenceProvider
from ..monitoring.presence_simulator import SimulatedPresenceProvider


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
        )
        self.mode_manager = ModeManager()
        self.stop_event = threading.Event()
        self.state = LifecycleState.STOPPED
        self.device_session_id = str(uuid.uuid4())
        self._device_registered = False
        self._device_session_confirmed = False
        self.sessions = ApplicationSessionManager()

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
            IPCCommand.SUBMIT_ADMIN_LOGIN:  self._ipc_submit_admin_login,
            IPCCommand.LOGOUT_ADMIN:        self._ipc_logout_admin,
            IPCCommand.GET_ADMIN_SESSION:   self._ipc_get_admin_session,
        }

    def _ipc_get_status(self, _req: dict[str, Any]) -> dict[str, Any]:
        return {
            "lifecycle": str(self.state),
            **self.mode_manager.state_snapshot(),
        }

    def _ipc_get_mode(self, _req: dict[str, Any]) -> dict[str, Any]:
        return {"agent_mode": str(self.mode_manager.agent_mode)}

    def _ipc_request_user_mode(self, _req: dict[str, Any]) -> dict[str, Any]:
        # USER is the default; if somehow in a non-admin terminal state, reset.
        if self.mode_manager.state not in {ModeState.ADMIN_ACTIVE}:
            self.mode_manager.reset_to_user()
        return {"mode_state": str(self.mode_manager.state)}

    def _ipc_request_admin_mode(self, _req: dict[str, Any]) -> dict[str, Any]:
        event_id = str(uuid.uuid4())
        self.mode_manager.begin_admin_attempt(event_id)
        self._create_admin_access_attempt(event_id)
        # Register the event_id so the server will accept SUBMIT_ADMIN_LOGIN for it
        self.ipc_server.register_pending_event(event_id)
        return {"event_id": event_id, "status": str(ModeState.ADMIN_PENDING)}

    def _ipc_cancel_admin_mode(self, req: dict[str, Any]) -> dict[str, Any]:
        event_id = req.get("event_id", "")
        if event_id:
            self.client.cancel_admin_access_attempt(event_id)
        self.mode_manager.cancel_admin_attempt()
        return {"mode_state": str(ModeState.USER), "status": "CANCELLED"}

    def _ipc_submit_admin_login(self, req: dict[str, Any]) -> dict[str, Any]:
        """Backend validates credentials; password is used exactly once and not retained."""
        event_id = req.get("event_id", "")
        username = req.get("username", "")
        password = req.get("password", "")
        result = self.client.admin_login({
            "event_id": event_id,
            "device_id": self.identity.device_id,
            "username": username,
            "password": password,
        })
        # Immediately wipe local references to the credential
        password = ""
        del password
        if result is None:
            return error_response(IPCError.AUTH_FAILED, "Authentication failed")
        session = AdminSessionSnapshot(
            admin_session_id=result.get("admin_session_id", ""),
            admin_id=result.get("admin_id", ""),
            role=result.get("role", ""),
            device_id=self.identity.device_id,
            started_at=datetime.now(timezone.utc).isoformat(),
            expires_at=result.get("expires_at", ""),
            status="ACTIVE",
        )
        self.mode_manager.authorize_admin(session)
        snap = session.as_dict()
        # Never include the backend token in the IPC response
        return {"mode_state": str(ModeState.ADMIN_ACTIVE), **snap}

    def _ipc_logout_admin(self, _req: dict[str, Any]) -> dict[str, Any]:
        snap = self.mode_manager.admin_session_snapshot()
        if snap:
            self.client.admin_logout(snap.admin_session_id)
        self.mode_manager.logout_admin()
        return {"mode_state": str(ModeState.ADMIN_LOGGED_OUT)}

    def _ipc_get_admin_session(self, _req: dict[str, Any]) -> dict[str, Any]:
        snap = self.mode_manager.admin_session_snapshot()
        if snap is None:
            return {"admin_session": None, "mode_state": str(self.mode_manager.state)}
        return {"admin_session": snap.as_dict(), "mode_state": str(self.mode_manager.state)}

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

    def _ensure_backend_session(self) -> None:
        if not self._device_registered:
            if hasattr(self.client, "load_persisted_device_token"):
                self.client.load_persisted_device_token()
            reg_result = self.client.register_device(self.identity.as_dict())
            self._device_registered = reg_result is not False
        if not self._device_session_confirmed:
            session_result = self.client.start_device_session({
                "session_id": self.device_session_id,
                "device_id": self.identity.device_id,
                "mode": str(self.mode_manager.agent_mode),
            })
            if session_result is not None:
                self.device_session_id = session_result
                self._device_session_confirmed = True
            elif not isinstance(self.client, BackendClient):
                # Test doubles may not return a session string
                self._device_session_confirmed = True

    def start(self) -> None:
        configure_logging(self.config.log_level)
        self.state = LifecycleState.STARTING
        self._ensure_backend_session()
        if hasattr(self.client, "send_heartbeat"):
            self.client.send_heartbeat({
                "device_id": self.identity.device_id,
                "pc_number": self.identity.pc_number,
                "status": "active",
                "timestamp": time.time(),
            })
        self.file_activity = FileActivityMonitor(
            self.config.file_monitor_enabled,
            self.config.file_monitor_paths,
            self.config.file_monitor_excludes,
            self.identity.device_id,
            self.device_session_id,
            lambda event: self.client.send_file_activity(event.as_dict()),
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
        try:
            while not self.stop_event.is_set():
                try:
                    self._ensure_backend_session()
                except Exception as e:
                    core_logger.warning("Failed to ensure backend session: %s", e)

                if hasattr(self.client, "send_heartbeat"):
                    try:
                        self.client.send_heartbeat({
                            "device_id": self.identity.device_id,
                            "pc_number": self.identity.pc_number,
                            "status": "active",
                            "timestamp": time.time(),
                        })
                    except Exception as e:
                        core_logger.warning("Failed to send heartbeat: %s", e)

                active_session_id = self.device_session_id if self._device_session_confirmed else None
                snapshot = None
                try:
                    snapshot = telemetry.collect()
                    self.client.send_telemetry({
                        "device_id": self.identity.device_id,
                        "device_session_id": active_session_id,
                        **snapshot.as_dict(),
                    })
                except Exception as e:
                    core_logger.warning("Telemetry collection/transmission failed: %s", e)

                state = None
                try:
                    state = activity.current_state()
                    self.client.send_activity({
                        "device_id": self.identity.device_id,
                        "device_session_id": active_session_id,
                        "recorded_at": time.time(),
                        **state.__dict__,
                    })
                except Exception as e:
                    core_logger.warning("Activity collection/transmission failed: %s", e)

                try:
                    process_name = applications.active_process_name() if self.config.application_monitor_enabled else None
                    closed, current = self.sessions.observe(process_name, time.time())
                    if closed:
                        self._send_application_session(closed)
                    if self._device_session_confirmed:
                        web_event = web_activity.collect(self.identity.device_id, self.device_session_id)
                        if web_event:
                            self.client.send_web_activity(web_event.as_dict())
                except Exception as e:
                    core_logger.warning("Application/web activity tracking failed: %s", e)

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
                    if hasattr(self.client, 'send_decision'):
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
                except Exception as e:
                    core_logger.error(f"Failed to evaluate workstation: {e}")
                
                # Isolated diagnostics-only webcam presence evaluation (metadata only)
                if self.webcam_diagnostics_provider is not None and getattr(self.config, "webcam_presence_enabled", False):
                    try:
                        diag_result = self.webcam_diagnostics_provider.evaluate_diagnostics()
                        diag_payload = diag_result.to_dict()
                        diag_payload["device_id"] = self.identity.device_id
                        self.client.send_presence_diagnostics(diag_payload)
                    except Exception as e:
                        core_logger.warning(f"Webcam presence diagnostics evaluation failed: {e}")

                try:
                    self.client.flush()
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
        if closed:
            self._send_application_session(closed)
        if self.device_session_id and self._device_session_confirmed:
            self.client.end_device_session(
                self.device_session_id,
                {"ended_at": datetime.now(timezone.utc).timestamp(), "status": "stopped"},
            )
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