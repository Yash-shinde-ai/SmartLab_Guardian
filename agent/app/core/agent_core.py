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
RAISE_HAND / CANCEL_HAND / GET_HAND_STATUS → student help queue
GET_NOTIFICATIONS   → instructor messages / screen locks waiting for the UI
COMMAND_DONE        → UI reports the outcome of a queued instructor command
GET_VISION_CONFIG / VISION_REPORT → webcam sampling handed to the UI in service mode
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from .config import AgentConfig
from .identity import DeviceIdentity
from .lifecycle import LifecycleState
from .logging import configure_logging
from .mode import AdminSessionSnapshot, AgentMode, ModeManager, ModeState
from .decision import Decision, DecisionEngine, DecisionResult, ScheduleState, WorkstationContext, WorkstationState
from .workstation import WorkstationStateEngine
from .shutdown_controller import ShutdownController, ShutdownState
from .workload import WorkloadDetector
from .content_guard import ContentGuard
from .commands import CommandRelay
from ..communication.buffer import EventBuffer
from ..communication.client import BackendClient
from ..ipc.protocol import IPCCommand, IPCError, error_response
from ..ipc.server import IPCServer
from ..monitoring.activity import ActivityState, UserActivityMonitor
from ..monitoring.applications import ApplicationMonitor
from ..monitoring.file_activity import FileActivityMonitor
from ..monitoring.sessions import ApplicationSessionManager
from ..monitoring.telemetry import SystemTelemetry, TelemetrySnapshot
from ..monitoring.web_activity import WebActivityMonitor
from ..monitoring.windows_sessions import SessionWatcher
from ..monitoring.presence import PresenceProvider, PresenceState, UnavailablePresenceProvider
from ..monitoring.vision import ReportedVision, VisionMonitor

AGENT_VERSION = "1.1.0"

logger = logging.getLogger(__name__)


class AgentCore:
    def __init__(
        self,
        config: AgentConfig,
        client: BackendClient | None = None,
        *,
        presence_provider: PresenceProvider | None = None,
        interactive_session: bool = True,
    ) -> None:
        self.config = config
        self.identity = DeviceIdentity.from_config(config)
        self.client = client or BackendClient(
            config.backend_url,
            EventBuffer(config.buffer_path, config.buffer_max_events),
            agent_token=config.agent_token,
            ca_bundle=config.ca_bundle,
        )
        self.interactive_session = interactive_session
        self.mode_manager = ModeManager()
        self.stop_event = threading.Event()
        self.state = LifecycleState.STOPPED
        self.device_session_id = str(uuid.uuid4())
        self.sessions = ApplicationSessionManager()
        self.presence_provider = presence_provider or UnavailablePresenceProvider()
        self.workstation_state = WorkstationStateEngine(DecisionEngine())
        self.shutdown_controller = ShutdownController(self.config, self.client, device_session_id=self.device_session_id)
        self._last_decision = None
        self._last_control: dict[str, Any] | None = None
        self.session_watcher = SessionWatcher(watch_lock=interactive_session)
        self.content_guard = ContentGuard(config.enforcement_enabled)
        self.commands = CommandRelay(
            report=lambda command_id, status, result: self.client.command_result(
                self.identity.device_id, command_id, status, result),
            direct=interactive_session,
        )
        # In the user's session the agent samples the camera itself; as a service the student UI does it.
        self.vision: VisionMonitor = (
            VisionMonitor(
                config.vision_enabled, interval=config.vision_interval, detector_spec=config.vision_detector,
                camera_index=config.vision_camera_index,
            ) if interactive_session else ReportedVision(config.vision_enabled, interval=config.vision_interval)
        )
        self._last_decision_at = 0.0
        self._admin_access_token: str | None = None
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
            IPCCommand.GET_SHUTDOWN_WARNING: lambda _: self.shutdown_controller.status(),
            IPCCommand.ACK_SHUTDOWN_WARNING: self._ipc_ack_shutdown,
            IPCCommand.CANCEL_SHUTDOWN: self._ipc_cancel_shutdown,
            IPCCommand.RAISE_HAND: self._ipc_raise_hand,
            IPCCommand.CANCEL_HAND: self._ipc_cancel_hand,
            IPCCommand.GET_HAND_STATUS: self._ipc_hand_status,
            IPCCommand.GET_NOTIFICATIONS: self._ipc_notifications,
            IPCCommand.COMMAND_DONE: self._ipc_command_done,
            IPCCommand.GET_VISION_CONFIG: self._ipc_vision_config,
            IPCCommand.VISION_REPORT: self._ipc_vision_report,
        }

    # -- student features ------------------------------------------------------------------------------------
    def _hand_reply(self, result: dict[str, Any] | None) -> dict[str, Any]:
        if result is None:
            return error_response(IPCError.SERVICE_BUSY, "The lab server could not be reached. Try again.")
        return {"hand": result}

    def _ipc_raise_hand(self, req: dict[str, Any]) -> dict[str, Any]:
        message = str(req.get("message") or "").strip()[:200] or None
        return self._hand_reply(self.client.raise_hand(self.identity.device_id, self.session_watcher.primary, message))

    def _ipc_cancel_hand(self, _req: dict[str, Any]) -> dict[str, Any]:
        return self._hand_reply(self.client.lower_hand(self.identity.device_id))

    def _ipc_hand_status(self, _req: dict[str, Any]) -> dict[str, Any]:
        return self._hand_reply(self.client.hand_status(self.identity.device_id))

    def _ipc_notifications(self, _req: dict[str, Any]) -> dict[str, Any]:
        control = self._last_control or {}
        return {
            "commands": self.commands.pending(),
            "exam_mode": bool(control.get("exam_mode")),
            "camera_active": self.vision.active,
        }

    def _ipc_command_done(self, req: dict[str, Any]) -> dict[str, Any]:
        try:
            done = self.commands.done(str(req.get("command_id", "")), str(req.get("status", "")), str(req.get("result") or ""))
        except ValueError:
            return error_response(IPCError.MALFORMED_REQUEST, "status must be COMPLETED or FAILED")
        return {"accepted": done}

    def _ipc_vision_config(self, _req: dict[str, Any]) -> dict[str, Any]:
        return {
            "enabled": self.vision.active and not self.interactive_session,
            "interval": self.config.vision_interval, "detector": self.config.vision_detector,
            "camera_index": self.config.vision_camera_index,
        }

    def _ipc_vision_report(self, req: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(self.vision, ReportedVision) or not isinstance(req.get("observation"), dict):
            return error_response(IPCError.NOT_AUTHORIZED, "Vision reports are not expected")
        try:
            return {"accepted": self.vision.record(req["observation"])}
        except ValueError as exc:
            return error_response(IPCError.MALFORMED_REQUEST, f"invalid {exc}")

    def _apply_control(self, control: dict[str, Any] | None) -> None:
        if control is None:
            return  # offline: keep the current camera state until the server answers again
        self.commands.receive(control.get("commands"))
        vision = control.get("vision")
        self.vision.apply(bool(isinstance(vision, dict) and vision.get("enabled")))

    def _ipc_ack_shutdown(self, request: dict) -> dict:
        self.shutdown_controller.warning_visible(request.get("event_id", ""))
        return self.shutdown_controller.status()

    def _ipc_cancel_shutdown(self, request: dict) -> dict:
        return {"cancelled": self.shutdown_controller.cancel("LOCAL_USER_CANCELLED", request.get("event_id", ""))}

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
        self._admin_access_token = result.get("access_token")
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
        token, self._admin_access_token = self._admin_access_token, None
        if token:
            self.client.admin_logout(token)
        self.mode_manager.logout_admin()
        return {"mode_state": str(ModeState.ADMIN_LOGGED_OUT)}

    def _ipc_get_admin_session(self, _req: dict[str, Any]) -> dict[str, Any]:
        snap = self.mode_manager.admin_session_snapshot()
        if snap and self._admin_access_token:
            try:
                expiration = datetime.fromisoformat(snap.expires_at)
                if expiration.tzinfo is None:
                    expiration = expiration.replace(tzinfo=timezone.utc)
                if expiration <= datetime.now(timezone.utc) or not self.client.admin_session_valid(self._admin_access_token):
                    self.mode_manager.expire_admin()
                    self._admin_access_token = None
                    snap = None
            except ValueError:
                self.mode_manager.expire_admin()
                self._admin_access_token = None
                snap = None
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
        self.client.register_device({**self.identity.as_dict(), "agent_version": AGENT_VERSION})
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
        telemetry = SystemTelemetry()
        activity = UserActivityMonitor()
        applications = ApplicationMonitor()
        web_activity = WebActivityMonitor(self.config.web_monitor_enabled)
        try:
            self.start()
            while not self.stop_event.is_set():
                snapshot = telemetry.collect()
                self.client.send_telemetry({
                    "device_id": self.identity.device_id,
                    "device_session_id": self.device_session_id,
                    **snapshot.as_dict(),
                })
                state = activity.current_state() if self.interactive_session else ActivityState(None, None, None)
                self.client.send_activity({
                    "device_id": self.identity.device_id,
                    "device_session_id": self.device_session_id,
                    **state.__dict__,
                })
                process_name = applications.active_process_name() if self.config.application_monitor_enabled and self.interactive_session else None
                closed, _ = self.sessions.observe(process_name, time.time())
                if closed:
                    self._send_application_session(closed)
                web_event = web_activity.collect(self.identity.device_id, self.device_session_id)
                if web_event:
                    self.client.send_web_activity(web_event.as_dict())
                if self.config.agent_token:
                    self._update_decision(snapshot, state, process_name, telemetry, activity, applications)
                    self.check_security()
                    observation = self.vision.take_unsent()
                    if observation is not None:
                        self.client.send_vision(self.identity.device_id, observation.as_payload())

                self.client.flush()
                self.stop_event.wait(self.config.telemetry_interval)
        except Exception:
            self.state = LifecycleState.ERROR
            raise
        finally:
            self.stop()

    def _decision_for(
        self, snapshot: TelemetrySnapshot, state: ActivityState, process_name: str | None,
    ) -> tuple[DecisionResult, int]:
        control = self.client.control_snapshot(self.identity.device_id, self.shutdown_controller.event_id)
        self._last_control = control
        self._apply_control(control)
        presence = PresenceState.UNKNOWN
        try:
            reading = self.vision.read_presence() if self.vision.active else None
            if reading is None or reading.state == PresenceState.UNKNOWN:
                reading = self.presence_provider.read_presence()
            age = (datetime.now(timezone.utc) - reading.timestamp).total_seconds()
            if 0 <= age <= max(5, self.config.telemetry_interval * 2):
                presence = reading.state
            if self.config.shutdown_execution_enabled and reading.provider_name in {"SIMULATED", "unknown"}:
                presence = PresenceState.UNKNOWN
        except (AttributeError, TypeError, ValueError, OSError):
            reading = None
            logger.warning("Presence reading unavailable")
        if state.idle_seconds is not None and state.idle_seconds <= self.config.telemetry_interval * 2:
            presence = PresenceState.PRESENT
        context = WorkstationContext(presence, state.idle_seconds, snapshot.cpu_percent, online=control is not None)
        if not control:
            return self.workstation_state.evaluate(replace(context, policy_known=False)), 0
        if control.get("cancelled"):
            self.shutdown_controller.cancel("ADMIN_CANCELLED")
            context = replace(context, override="KEEP_ON")
        if control.get("keep_on"):
            context = replace(context, override="KEEP_ON")
        policy = control.get("policy")
        if not isinstance(policy, dict):
            return self.workstation_state.evaluate(replace(context, policy_known=False)), 0
        try:
            if policy["minimum_confidence"] is not None and presence == PresenceState.ABSENT and (
                reading is None or reading.confidence is None or reading.confidence < policy["minimum_confidence"]
            ):
                context = replace(context, presence=PresenceState.UNKNOWN)
            context = replace(
                context,
                policy_id=policy["id"], policy_version=policy["version"],
                schedule=ScheduleState.ACTIVE_SCHEDULE if control["schedule_active"] else ScheduleState.NO_SCHEDULE,
                workload=WorkloadDetector(set(policy["protected_workloads"])).running_workload(process_name),
            )
            decision = DecisionEngine(idle_threshold_seconds=policy["idle_threshold_seconds"]).evaluate(context)
            if decision.decision == Decision.SHUTDOWN_CANDIDATE and not policy["shutdown_window_open"]:
                decision = replace(decision, decision=Decision.KEEP_ON, reasons=("SHUTDOWN_WINDOW_CLOSED",))
            return decision, policy["warning_duration_seconds"]
        except (KeyError, TypeError, ValueError):
            return self.workstation_state.evaluate(replace(context, policy_known=False)), 0

    def _update_decision(self, snapshot, state, process_name, telemetry, activity, applications) -> None:
        decision, warning_seconds = self._decision_for(snapshot, state, process_name)

        def confirm() -> bool:
            if self.stop_event.is_set():
                return False
            fresh_state = activity.current_state() if self.interactive_session else ActivityState(None, None, None)
            foreground = applications.active_process_name() if self.interactive_session else None
            checked, _ = self._decision_for(telemetry.collect(), fresh_state, foreground)
            return checked.decision == Decision.SHUTDOWN_CANDIDATE and (
                checked.policy_id, checked.policy_version
            ) == (decision.policy_id, decision.policy_version)

        self.shutdown_controller.update(decision, warning_seconds=warning_seconds, final_check=confirm)
        state = {
            ShutdownState.CANDIDATE: WorkstationState.WARNING,
            ShutdownState.COUNTDOWN: WorkstationState.SHUTDOWN_PENDING,
        }.get(self.shutdown_controller.status()["status"], decision.state)
        fingerprint = (state, decision.decision, decision.reasons, decision.policy_id, decision.policy_version)
        now = time.monotonic()
        if fingerprint != self._last_decision or now - self._last_decision_at >= 60:
            if self.client.send_decision({
                "device_id": self.identity.device_id,
                "device_session_id": self.device_session_id,
                "state": state, "decision": decision.decision,
                "reason": ", ".join(decision.reasons), "policy_id": decision.policy_id,
                "policy_version": decision.policy_version, "recorded_at": decision.timestamp.isoformat(),
            }):
                self._last_decision, self._last_decision_at = fingerprint, now

    def _security_event(self, kind: str, **fields: Any) -> None:
        self.client.send_security_event({
            "event_id": str(uuid.uuid4()), "device_id": self.identity.device_id, "kind": kind,
            "recorded_at": datetime.now(timezone.utc).isoformat(), **fields,
        })

    def check_security(self) -> None:
        """Report sign-in changes and restricted applications. Never raises into the main loop."""
        try:
            if self.config.session_monitor_enabled:
                for event in self.session_watcher.poll():
                    self._security_event(event.kind, windows_user=event.windows_user)
            control = self._last_control or {}
            rules = control.get("restrictions")
            if isinstance(rules, dict):
                # Policy lists merged with exam-mode lists by the server.
                policy = {"restricted_applications": rules.get("applications"), "enforce_restrictions": rules.get("enforce")}
            else:
                policy = control.get("policy")
            for violation in self.content_guard.check(policy):
                self._security_event(
                    "RESTRICTED_APPLICATION", process_name=violation.process_name,
                    windows_user=violation.windows_user, action_taken=violation.action_taken,
                )
        except Exception:  # noqa: BLE001 - monitoring must not stop the agent
            logger.exception("Security monitoring failed")

    def stop(self) -> None:
        if self.state in {LifecycleState.STOPPED, LifecycleState.STOPPING}:
            return
        self.state = LifecycleState.STOPPING
        self.stop_event.set()
        self.shutdown_controller.cancel("AGENT_STOPPED")
        self.vision.stop()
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
