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
RAISE_HAND / CANCEL_HAND / GET_HAND_STATUS → student help queue
GET_NOTIFICATIONS   → instructor messages / screen locks waiting for the UI
COMMAND_DONE        → UI reports the outcome of a queued instructor command
GET_VISION_CONFIG / VISION_REPORT → webcam sampling handed to the UI in service mode
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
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
from .commands import CommandRelay
from .content_guard import ContentGuard
from .workstation import WorkstationStateEngine
from .shutdown_controller import ShutdownController, ShutdownState
from .workload import WorkloadDetector
from .content_guard import ContentGuard
from .commands import CommandRelay
from ..communication.buffer import EventBuffer
from ..communication.client import BackendClient
from ..communication.secure_storage import write_restricted_secret_file
from ..ipc.protocol import IPCCommand, IPCError, error_response
from ..ipc.server import IPCServer
from ..monitoring.activity import ActivityState, UserActivityMonitor
from ..monitoring.applications import ApplicationMonitor, RestrictedApplicationMonitor
from ..monitoring.file_activity import FileActivityMonitor
from ..monitoring.sessions import ApplicationSessionManager
from ..monitoring.telemetry import SystemTelemetry, TelemetrySnapshot
from ..monitoring.browser_bridge import BrowserExtensionBridge
from ..monitoring.web_activity import BrowserSessionReconciler, WebActivityMonitor, domain_matches
from ..monitoring.windows_sessions import SessionWatcher, workstation_locked
from ..monitoring.presence import (
    PresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    SensorHealthStatus,
)
from ..monitoring.presence_simulator import SimulatedPresenceProvider
from ..monitoring.vision import ReportedVision, VisionMonitor
from ...ui.startup_logging import log_startup_event

AGENT_VERSION = "1.1.0"

logger = logging.getLogger("agent.core")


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
        *,
        interactive_session: bool = True,
    ) -> None:
        self.config = config
        self.identity = DeviceIdentity.from_config(config)
        self.client = client or BackendClient(
            config.backend_url,
            EventBuffer(config.buffer_path, config.buffer_max_events),
            device_token_path=config.device_token_path,
            enrollment_code_path=config.enrollment_code_path,
            agent_token=config.agent_token,
            ca_bundle=config.ca_bundle,
        )
        self.interactive_session = interactive_session
        self.mode_manager = ModeManager()
        self._admin_session_token: str | None = None
        self._admin_access_token: str | None = None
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
            device_session_id=self.device_session_id,
            interactive_session=interactive_session,
        )
        self._last_decision = None
        self._last_control: dict[str, Any] | None = (
            self.client.cached_control_snapshot() if hasattr(self.client, "cached_control_snapshot") else None
        )
        self.session_watcher = SessionWatcher(watch_lock=interactive_session)
        self.content_guard = ContentGuard(config.enforcement_enabled)
        self.commands = CommandRelay(
            report=lambda command_id, status, result: self.client.command_result(
                self.identity.device_id, command_id, status, result
            ),
            direct=interactive_session,
        )
        # In the user's session the agent samples the camera itself; as a service the student UI does it.
        self.vision: VisionMonitor | ReportedVision = (
            VisionMonitor(
                config.vision_enabled,
                interval=config.vision_interval,
                detector_spec=config.vision_detector,
                camera_index=config.vision_camera_index,
            )
            if interactive_session
            else ReportedVision(config.vision_enabled, interval=config.vision_interval)
        )
        self._last_decision_at = 0.0
        self._active_session_path = config.buffer_path.with_name("active_device_session.json")
        self._last_session_touch_mono = 0.0
        self._applications_helper = ApplicationMonitor()
        self._user_activity_helper = UserActivityMonitor()
        self.browser_reconciler = BrowserSessionReconciler(
            device_id=self.identity.device_id,
            state_path=config.buffer_path.with_name("browser_sessions.json"),
            emit_event=self._emit_extension_web_event,
            get_session_id=lambda: self.device_session_id,
            get_username=self._current_windows_username,
            get_idle_seconds=self._current_idle_seconds,
            is_locked=lambda: bool(workstation_locked()) if self.interactive_session else False,
            get_policy=self._current_browser_policy,
        )
        self.browser_bridge: BrowserExtensionBridge | None = None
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

        token = self._admin_session_token or self._admin_access_token
        server_revoked = not snap and pending_logout is None and previous_state is not ModeState.ADMIN_ACTIVE
        if session_id and token:
            server_revoked = self.client.admin_logout(token)
            if server_revoked:
                self._admin_session_token = None
                self._admin_access_token = None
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
            "retryable": bool(self._pending_admin_logout and (self._admin_session_token or self._admin_access_token)),
        }

    def _ipc_get_admin_session(self, _req: dict[str, Any]) -> dict[str, Any]:
        self._expire_admin_session()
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

    def _current_windows_username(self) -> str | None:
        if not self.interactive_session:
            return None
        try:
            return self._applications_helper.active_session_username()
        except Exception:  # noqa: BLE001
            return None

    def _current_idle_seconds(self) -> float | None:
        if not self.interactive_session:
            return None
        try:
            return getattr(self._user_activity_helper.current_state(), "idle_seconds", None)
        except Exception:  # noqa: BLE001
            return None

    def _current_browser_policy(self) -> dict[str, Any]:
        control = self._last_control
        if not isinstance(control, dict) and hasattr(self.client, "cached_control_snapshot"):
            control = self.client.cached_control_snapshot()
        control = control if isinstance(control, dict) else {}
        rules = control.get("restrictions") if isinstance(control.get("restrictions"), dict) else {}
        policy = control.get("policy") if isinstance(control.get("policy"), dict) else {}
        raw_domains = rules.get("domains") if rules.get("domains") is not None else policy.get("restricted_domains")
        restricted_domains = [str(item).strip().lower() for item in (raw_domains or []) if str(item).strip()]
        raw_excluded = policy.get("privacy_excluded_domains")
        excluded_domains = [str(item).strip().lower() for item in (raw_excluded or []) if str(item).strip()]
        return {
            "restricted_domains": restricted_domains,
            "enforce": bool(rules.get("enforce")),
            "exam_mode": bool(control.get("exam_mode")),
            "policy_version": policy.get("version"),
            "capture_full_url": policy.get("capture_full_url", True) is not False,
            "privacy_excluded_domains": excluded_domains,
            "web_monitor_enabled": bool(self.config.web_monitor_enabled),
            "device_id": self.identity.device_id,
        }

    def _browser_bridge_status(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "agent_version": AGENT_VERSION,
            "device_id": self.identity.device_id,
            "lab_name": self.identity.lab_name,
            "device_session_id": self.device_session_id if self._device_session_confirmed else None,
            "authenticated": self._is_backend_authenticated(),
            "mode_state": str(self.mode_manager.state),
            "web_monitor_enabled": bool(self.config.web_monitor_enabled),
        }

    def _emit_extension_web_event(self, payload: dict[str, Any]) -> None:
        if getattr(self.client, "is_auth_blocked", False):
            return
        if self._is_backend_authenticated():
            self.client.send_web_activity(payload)
            self._sync_auth_from_client()
        elif bool(getattr(self.client, "has_device_token", False)) and hasattr(self.client, "buffer"):
            self.client.buffer.append("web_activity", payload)

    def _handle_extension_violation(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.mode_manager.state is ModeState.ADMIN_ACTIVE:
            return {"status": "suppressed_admin_mode"}
        domain = str(payload.get("domain") or "").strip().lower().rstrip(".")
        blocked = bool(payload.get("blocked", False))
        event_id = str(payload.get("event_id") or uuid.uuid4())
        policy = self._current_browser_policy()
        if not domain_matches(domain, policy.get("restricted_domains") or ()):
            return {"status": "not_restricted"}
        if getattr(self.client, "is_auth_blocked", False):
            return {"status": "auth_blocked"}
        detail_prefix = "During exam - " if policy.get("exam_mode") else ""
        detail_suffix = " (blocked)" if blocked else ""
        event_payload = {
            "event_id": event_id,
            "device_id": self.identity.device_id,
            "kind": "RESTRICTED_WEBSITE",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "detail": f"{detail_prefix}Restricted website: {domain}{detail_suffix}",
            "subject": domain,
            "action_taken": "BLOCKED" if blocked else "NONE",
            "severity": "HIGH" if policy.get("exam_mode") else "WARNING",
            "windows_user": self._current_windows_username(),
        }
        if self._is_backend_authenticated():
            self.client.send_security_event(event_payload)
            self._sync_auth_from_client()
        elif bool(getattr(self.client, "has_device_token", False)) and hasattr(self.client, "buffer"):
            self.client.buffer.append("workstation_security_event", event_payload)
        return {"status": "accepted", "event_id": event_id}

    def _persist_active_device_session(self) -> None:
        if not self._device_session_confirmed:
            return
        now_ts = time.time()
        self._last_session_touch_mono = time.monotonic()
        tmp_path = self._active_session_path.with_name(
            f"{self._active_session_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        try:
            self._active_session_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text(
                json.dumps({"session_id": self.device_session_id, "last_seen_at": now_ts}, separators=(",", ":")),
                encoding="utf-8",
            )
            os.replace(tmp_path, self._active_session_path)
        except OSError:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _clear_active_device_session(self) -> None:
        try:
            self._active_session_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _reconcile_interrupted_device_session(self) -> None:
        try:
            raw = json.loads(self._active_session_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return
        self._clear_active_device_session()
        if not isinstance(raw, dict):
            return
        prev_session_id = str(raw.get("session_id") or "").strip()
        if not prev_session_id or prev_session_id == self.device_session_id:
            return
        try:
            ended_at = float(raw.get("last_seen_at") or time.time())
        except (TypeError, ValueError):
            ended_at = time.time()
        if hasattr(self.client, "buffer"):
            self.client.buffer.append(
                "device_session_end",
                {"session_id": prev_session_id, "ended_at": ended_at, "status": "interrupted"},
            )

    def _send_file_activity(self, event: Any) -> None:
        if getattr(self.client, "is_auth_blocked", False):
            return
        payload = event.as_dict()
        if self._is_backend_authenticated():
            self.client.send_file_activity(payload)
            self._sync_auth_from_client()
        elif bool(getattr(self.client, "has_device_token", False)) and hasattr(self.client, "buffer"):
            self.client.buffer.append("file_activity", payload)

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
            reg_result = self.client.register_device({**self.identity.as_dict(), "agent_version": AGENT_VERSION})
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
                self._persist_active_device_session()
            elif not isinstance(self.client, BackendClient):
                # Test doubles may not return a session string
                self._device_session_confirmed = True
                self._persist_active_device_session()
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
        self._reconcile_interrupted_device_session()
        self.browser_reconciler.reconcile_interrupted()
        self._ensure_backend_session()
        if self._is_backend_authenticated() and hasattr(self.client, "send_heartbeat"):
            self.client.send_heartbeat({
                "device_id": self.identity.device_id,
                "pc_number": self.identity.pc_number,
                "status": "active",
                "timestamp": time.time(),
            })
            self._sync_auth_from_client()
        combined_excludes = (
            tuple(dict.fromkeys([*self.config.file_monitor_excludes, *FileActivityMonitor.DEFAULT_NOISE_EXCLUDES]))
            if self.config.file_monitor_paths
            else self.config.file_monitor_excludes
        )
        self.file_activity = FileActivityMonitor(
            self.config.file_monitor_enabled,
            self.config.file_monitor_paths,
            combined_excludes,
            self.identity.device_id,
            self.device_session_id,
            self._send_file_activity,
            session_id_provider=lambda: self.device_session_id,
            username_provider=self._current_windows_username,
        )
        self.file_activity.start()
        if getattr(self.config, "browser_bridge_enabled", True):
            bridge = BrowserExtensionBridge(
                port=int(getattr(self.config, "browser_bridge_port", 8765)),
                reconciler=self.browser_reconciler,
                get_status=self._browser_bridge_status,
                get_policy=self._current_browser_policy,
                on_violation=self._handle_extension_violation,
            )
            try:
                bridge.start()
                self.browser_bridge = bridge
            except OSError as exc:
                core_logger = logging.getLogger("agent.core")
                core_logger.warning("Could not bind browser extension bridge on loopback: %s", exc)
        self.ipc_server.start()
        if hasattr(self.presence_provider, "start"):
            try:
                self.presence_provider.start()
            except Exception as e:
                import logging
                logging.getLogger("agent.core").warning(f"Could not start presence provider: {e}")
        self.state = LifecycleState.RUNNING

    def run(self) -> None:
        core_logger = logging.getLogger("agent.core")
        telemetry = SystemTelemetry()
        activity = UserActivityMonitor()
        applications = ApplicationMonitor()
        web_activity = WebActivityMonitor(self.config.web_monitor_enabled)
        restricted_policy_refresh_at: float | None = None
        try:
            self.start()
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
                    state = activity.current_state() if self.interactive_session else ActivityState(None, None, None)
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

                process_name = None
                try:
                    process_name = applications.active_process_name() if self.config.application_monitor_enabled and self.interactive_session else None
                    closed, current = self.sessions.observe(process_name, time.time())
                    if closed and self._is_backend_authenticated():
                        self._send_application_session(closed)
                        self._sync_auth_from_client()
                    if (
                        self._device_session_confirmed
                        and self._is_backend_authenticated()
                        and not self.browser_reconciler.has_recent_extension_activity()
                        and self.browser_reconciler.active_visit_count == 0
                    ):
                        web_event = web_activity.collect(self.identity.device_id, self.device_session_id)
                        if web_event:
                            self.client.send_web_activity(web_event.as_dict())
                            self._sync_auth_from_client()
                    if self._device_session_confirmed and time.monotonic() - self._last_session_touch_mono >= 60.0:
                        self._persist_active_device_session()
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
                        if restricted_policy_refresh_at is None or now_monotonic - restricted_policy_refresh_at >= 300:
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
                                control_apps = self._control_restricted_app_names()
                                violations = self.restricted_application_monitor.collect_violations(
                                    applications.running_processes(),
                                    applications.active_session_username(),
                                    student_mode=True,
                                )
                                for violation in violations:
                                    if violation["process_name"].strip().lower() in control_apps:
                                        continue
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

                used_control_snapshot = False
                if self._is_backend_authenticated() and hasattr(self.client, "control_snapshot"):
                    try:
                        control = self.client.control_snapshot(self.identity.device_id, self.shutdown_controller.event_id)
                        if isinstance(control, dict):
                            self._update_decision_from_control(control, snapshot, state, process_name, telemetry, activity, applications)
                            used_control_snapshot = True
                    except Exception as e:
                        core_logger.warning("Control snapshot evaluation failed: %s", e)

                if not used_control_snapshot:
                    context_kwargs = {
                        "presence": reading.state,
                        "presence_provider": reading.provider_name,
                        "idle_seconds": state.idle_seconds if state else None,
                        "cpu_percent": snapshot.cpu_percent if snapshot else None,
                        "memory_percent": snapshot.memory_percent if snapshot else None,
                        "disk_percent": snapshot.disk_percent if snapshot else None,
                        "online": False,
                        "policy_known": False,
                    }
                    try:
                        context = WorkstationContext(**context_kwargs)
                        result = self.evaluate_workstation(context)
                        if self._is_backend_authenticated() and hasattr(self.client, "send_decision"):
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

                if self._is_backend_authenticated():
                    if getattr(self.client, "has_device_token", False):
                        self.check_security()
                    observation = self.vision.take_unsent()
                    if observation is not None:
                        self.client.send_vision(self.identity.device_id, observation.as_payload())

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

    def _update_decision_from_control(
        self,
        control: dict[str, Any] | None,
        snapshot: Any,
        state: Any,
        process_name: str | None,
        telemetry: Any,
        activity: Any,
        applications: Any,
    ) -> None:
        self._last_control = control
        self._apply_control(control)
        decision, warning_seconds = self._evaluate_with_control(control, snapshot, state, process_name)

        def confirm() -> bool:
            if self.stop_event.is_set():
                return False
            fresh_state = activity.current_state() if self.interactive_session else ActivityState(None, None, None)
            foreground = applications.active_process_name() if self.interactive_session else None
            fresh_control = self.client.control_snapshot(self.identity.device_id, self.shutdown_controller.event_id)
            checked, _ = self._evaluate_with_control(fresh_control, telemetry.collect(), fresh_state, foreground)
            return checked.decision == Decision.SHUTDOWN_CANDIDATE and (
                checked.policy_id, checked.policy_version
            ) == (decision.policy_id, decision.policy_version)

        self.shutdown_controller.update(decision, warning_seconds=warning_seconds, final_check=confirm)
        resolved_state = {
            ShutdownState.CANDIDATE: WorkstationState.WARNING,
            ShutdownState.COUNTDOWN: WorkstationState.SHUTDOWN_PENDING,
        }.get(self.shutdown_controller.status()["status"], decision.state)
        active_session_id = self.device_session_id if self._device_session_confirmed else None
        fingerprint = (resolved_state, decision.decision, decision.reasons, decision.policy_id, decision.policy_version)
        now = time.monotonic()
        if fingerprint != self._last_decision or now - self._last_decision_at >= 60:
            if self.client.send_decision({
                "device_id": self.identity.device_id,
                "device_session_id": active_session_id,
                "state": resolved_state,
                "decision": decision.decision,
                "reason": ", ".join(decision.reasons) if decision.reasons else "NONE",
                "policy_id": decision.policy_id,
                "policy_version": decision.policy_version,
                "recorded_at": decision.timestamp.isoformat(),
            }):
                self._last_decision, self._last_decision_at = fingerprint, now

    def _evaluate_with_control(
        self,
        control: dict[str, Any] | None,
        snapshot: Any,
        state: Any,
        process_name: str | None,
    ) -> tuple[DecisionResult, int]:
        presence = PresenceState.UNKNOWN
        reading = None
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
        if reading is not None:
            self.shutdown_controller.set_latest_presence_reading(reading)
        idle_seconds = state.idle_seconds if state else None
        cpu_percent = snapshot.cpu_percent if snapshot else None
        if idle_seconds is not None and idle_seconds <= self.config.telemetry_interval * 2:
            presence = PresenceState.PRESENT
        context = WorkstationContext(presence, idle_seconds, cpu_percent, online=control is not None)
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
                policy_id=policy["id"],
                policy_version=policy["version"],
                schedule=ScheduleState.ACTIVE_SCHEDULE if control["schedule_active"] else ScheduleState.NO_SCHEDULE,
                workload=WorkloadDetector(set(policy["protected_workloads"])).running_workload(process_name),
            )
            decision = DecisionEngine(idle_threshold_seconds=policy["idle_threshold_seconds"]).evaluate(context)
            if decision.decision == Decision.SHUTDOWN_CANDIDATE and not policy["shutdown_window_open"]:
                decision = replace(decision, decision=Decision.KEEP_ON, reasons=("SHUTDOWN_WINDOW_CLOSED",))
            return decision, policy["warning_duration_seconds"]
        except (KeyError, TypeError, ValueError):
            return self.workstation_state.evaluate(replace(context, policy_known=False)), 0

    def _decision_for(
        self, snapshot: TelemetrySnapshot, state: ActivityState, process_name: str | None,
    ) -> tuple[DecisionResult, int]:
        control = self.client.control_snapshot(self.identity.device_id, self.shutdown_controller.event_id)
        self._last_control = control
        self._apply_control(control)
        return self._evaluate_with_control(control, snapshot, state, process_name)

    def _update_decision(self, snapshot, state, process_name, telemetry, activity, applications) -> None:
        control = self.client.control_snapshot(self.identity.device_id, self.shutdown_controller.event_id)
        self._update_decision_from_control(control, snapshot, state, process_name, telemetry, activity, applications)

    def _security_event(self, kind: str, **fields: Any) -> None:
        self.client.send_security_event({
            "event_id": str(uuid.uuid4()), "device_id": self.identity.device_id, "kind": kind,
            "recorded_at": datetime.now(timezone.utc).isoformat(), **fields,
        })

    def _control_restricted_app_names(self) -> set[str]:
        control = self._last_control or {}
        rules = control.get("restrictions")
        raw_apps = rules.get("applications") if isinstance(rules, dict) else None
        if raw_apps is None and isinstance(control.get("policy"), dict):
            raw_apps = control["policy"].get("restricted_applications")
        return {str(name).strip().casefold() for name in (raw_apps or []) if str(name).strip()}

    def check_security(self) -> None:
        """Report sign-in changes and restricted applications. Never raises into the main loop."""
        try:
            if self.config.session_monitor_enabled:
                for event in self.session_watcher.poll():
                    self._security_event(event.kind, windows_user=event.windows_user)
            if self.mode_manager.state is not ModeState.USER:
                return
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
        if self.browser_bridge is not None:
            try:
                self.browser_bridge.stop()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Exception stopping browser bridge: %s", exc)
            self.browser_bridge = None
        try:
            self.browser_reconciler.close_all_active()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Exception closing active browser visits: %s", exc)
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
        self._clear_active_device_session()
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
