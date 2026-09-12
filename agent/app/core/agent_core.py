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
        self.sessions = ApplicationSessionManager()
        self.presence_provider: PresenceProvider = SimulatedPresenceProvider()
        self.workstation_state = WorkstationStateEngine(DecisionEngine())
        self.shutdown_controller = ShutdownController(self.config, self.client)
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

    def start(self) -> None:
        configure_logging(self.config.log_level)
        self.state = LifecycleState.STARTING
        self.client.register_device(self.identity.as_dict())
        self.client.start_device_session({
            "session_id": self.device_session_id,
            "device_id": self.identity.device_id,
            "mode": str(self.mode_manager.agent_mode),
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
        self.state = LifecycleState.RUNNING

    def run(self) -> None:
        self.start()
        telemetry = SystemTelemetry()
        activity = UserActivityMonitor()
        applications = ApplicationMonitor()
        web_activity = WebActivityMonitor(self.config.web_monitor_enabled)
        try:
            while not self.stop_event.is_set():
                snapshot = telemetry.collect()
                self.client.send_telemetry({
                    "device_id": self.identity.device_id,
                    "device_session_id": self.device_session_id,
                    **snapshot.as_dict(),
                })
                state = activity.current_state()
                self.client.send_activity({
                    "device_id": self.identity.device_id,
                    "device_session_id": self.device_session_id,
                    **state.__dict__,
                })
                process_name = applications.active_process_name() if self.config.application_monitor_enabled else None
                closed, current = self.sessions.observe(process_name, time.time())
                if closed:
                    self._send_application_session(closed)
                web_event = web_activity.collect(self.identity.device_id, self.device_session_id)
                if web_event:
                    self.client.send_web_activity(web_event.as_dict())
                # Evaluate Decision Engine and Shutdown Controller
                if self.config.shutdown_enabled:
                    # In a real implementation, workload, schedule, policy would be synced from backend
                    # For now, we simulate default known states to allow testing
                    context_kwargs = {
                        "presence": self.presence_provider.get_presence(),
                        "idle_seconds": state.idle_seconds if state else None,
                        "cpu_percent": snapshot.cpu_percent,
                        "memory_percent": snapshot.memory_percent,
                        "disk_percent": snapshot.disk_percent,
                    }
                    try:
                        from .decision import WorkstationContext
                        context = WorkstationContext(**context_kwargs)
                        result = self.evaluate_workstation(context)
                        # We might also want to send the decision result to backend
                        if hasattr(self.client, 'send_decision'):
                            self.client.send_decision(result.as_dict())
                    except Exception as e:
                        import logging
                        logging.getLogger("agent.core").error(f"Failed to evaluate workstation: {e}")
                
                self.client.flush()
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
        if self.file_activity:
            self.file_activity.stop()
        closed = self.sessions.finish(time.time())
        if closed:
            self._send_application_session(closed)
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
            "device_session_id": self.device_session_id,
        })