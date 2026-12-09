from enum import StrEnum
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx

from ..core.config import backend_url_uses_secure_transport
from .buffer import EventBuffer
from .secure_storage import write_restricted_secret_file

logger = logging.getLogger("agent.backend")


_PERMANENT_CLIENT_ERRORS = {400, 401, 403, 422}
_AUTH_REJECTION_CODES = {401, 403}
_DEVICE_AUTH_EXEMPT_EVENTS = {"admin_login", "admin_logout", "admin_access_cancel"}
_RECOVERABLE_BACKOFF_SECONDS = (5.0, 10.0, 20.0, 40.0, 60.0)
_KNOWN_DIAGNOSTIC_ENDPOINTS = {
    "/api/v1/devices/register",
    "/api/v1/telemetry",
    "/api/v1/activity",
    "/api/v1/application-sessions",
    "/api/v1/device-sessions",
    "/api/v1/web-activity",
    "/api/v1/file-activity",
    "/api/v1/diagnostics/presence",
    "/api/v1/admin/access-attempt",
    "/api/v1/shutdown-events",
    "/api/v1/security/events",
    "/api/v1/decisions",
    "/api/v1/auth/admin/login",
    "/api/v1/auth/admin/logout",
}


class AgentAuthState(StrEnum):
    UNENROLLED = "UNENROLLED"
    ENROLLING = "ENROLLING"
    AUTHENTICATED = "AUTHENTICATED"
    AUTH_FAILED = "AUTH_FAILED"
    BACKEND_UNAVAILABLE = "BACKEND_UNAVAILABLE"


def _secret_digest(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _delivery_error_category(status_code: int | None) -> str:
    if status_code in _AUTH_REJECTION_CODES:
        return "authentication_rejected"
    if status_code == 422:
        return "validation_rejected"
    if status_code is not None and status_code >= 500:
        return "server_error"
    if status_code is not None and status_code >= 400:
        return "client_error"
    return "transport_error"


def _diagnostic_endpoint(path: str) -> str:
    if path.startswith("/api/v1/devices/") and path.endswith("/heartbeat"):
        return "/api/v1/devices/{device_id}/heartbeat"
    if path.startswith("/api/v1/device-sessions/") and path.endswith("/end"):
        return "/api/v1/device-sessions/{session_id}/end"
    if path.startswith("/api/v1/admin/access-attempt/") and path.endswith("/cancel"):
        return "/api/v1/admin/access-attempt/{event_id}/cancel"
    if path.startswith("/api/v1/agent/"):
        if "/commands/" in path and path.endswith("/result"):
            return "/api/v1/agent/{device_id}/commands/{command_id}/result"
        suffix = path.rsplit("/", 1)[-1]
        if suffix in {"shutdown", "security-events", "control"}:
            return f"/api/v1/agent/{{device_id}}/{suffix}"
    if path.startswith("/api/v1/workstation-enrollments/"):
        suffix = path.rsplit("/", 1)[-1]
        if suffix in {"exchange", "confirm", "retry"}:
            return f"/api/v1/workstation-enrollments/{{device_id}}/{suffix}"
    normalized_path = path.split("?", 1)[0]
    if normalized_path in _KNOWN_DIAGNOSTIC_ENDPOINTS:
        return normalized_path
    return "/api/v1/{unknown}"


class BackendClient:
    def __init__(
        self,
        base_url: str,
        buffer: EventBuffer,
        timeout: float = 5.0,
        transport: Any = None,
        device_token_path: str | Path | None = None,
        enrollment_code_path: str | Path | None = None,
        backoff_schedule: tuple[float, ...] = _RECOVERABLE_BACKOFF_SECONDS,
        *,
        agent_token: str = "",
        ca_bundle: str = "",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.buffer = buffer
        self.restricted_applications_cache_path = buffer.path.with_name("restricted-applications.json")
        self.restricted_applications_debounce_path = buffer.path.with_name("restricted-applications-debounce.json")
        self.control_snapshot_cache_path = buffer.path.with_name("control-snapshot.json")
        self._restricted_applications_cache = self._read_restricted_applications_cache()
        self.timeout = timeout
        self._agent_token = agent_token.strip()
        # A private lab CA (self-hosted HTTPS) is trusted through SMARTLAB_CA_BUNDLE; otherwise the system store.
        verify: Any = ca_bundle or True
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            verify=verify,
        )
        self._last_status_code: int | None = None
        self._delivery_diagnostics_path = buffer.path.with_name("delivery-diagnostics.jsonl")
        self._delivery_diagnostics_lock = Lock()
        self._delivery_diagnostics_handler: RotatingFileHandler | None = None
        if device_token_path is None:
            token_path = os.getenv("SMARTLAB_DEVICE_TOKEN_PATH")
            device_token_path = token_path if token_path else buffer.path.parent / "device.token"
        self.device_token_path = Path(device_token_path)
        if enrollment_code_path is None:
            enrollment_code_path = os.getenv("SMARTLAB_DEVICE_ENROLLMENT_CODE_PATH")
            if not enrollment_code_path:
                enrollment_code_path = buffer.path.parent / "enrollment.code"
        self.enrollment_code_path = Path(enrollment_code_path)
        self._backoff_schedule = backoff_schedule or _RECOVERABLE_BACKOFF_SECONDS
        self._device_token: str | None = None
        self._auth_state = AgentAuthState.UNENROLLED
        self._auth_diagnostic = "Device token missing; workstation requires enrollment."
        self._auth_blocked = False
        self._legacy_registered = False
        self._failed_token_digest: str | None = None
        self._failed_code_digest: str | None = None
        self._unauthenticated_probe_attempted = False
        self._recoverable_failures = 0
        self._next_retry_at = 0.0
        self._last_logged_auth_key: tuple[str, str] | None = None
        self._load_device_token()
        if not self._device_token and self._agent_token:
            self._auth_state = AgentAuthState.AUTHENTICATED
            self._auth_diagnostic = "Static agent token configured."

    @property
    def auth_state(self) -> AgentAuthState:
        return self._auth_state

    @property
    def auth_diagnostic(self) -> str:
        return self._auth_diagnostic

    @property
    def has_device_token(self) -> bool:
        return bool(self._device_token or self._agent_token)

    @property
    def is_auth_blocked(self) -> bool:
        return self._auth_blocked

    @property
    def is_authenticated(self) -> bool:
        if self._auth_blocked:
            return False
        return bool(self._device_token or self._agent_token) or self._legacy_registered

    def _log_delivery_failure(
        self,
        method: str,
        path: str,
        status_code: int | None,
        response: httpx.Response | None = None,
    ) -> None:
        diagnostic = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "method": method.upper(),
            "endpoint": _diagnostic_endpoint(path),
            "status_code": status_code,
            "error_category": _delivery_error_category(status_code),
            "request_id": self._safe_request_id(response),
        }
        line = json.dumps(diagnostic, separators=(",", ":"), sort_keys=True)
        try:
            with self._delivery_diagnostics_lock:
                if self._delivery_diagnostics_handler is None:
                    self._delivery_diagnostics_path.parent.mkdir(parents=True, exist_ok=True)
                    self._delivery_diagnostics_handler = RotatingFileHandler(
                        self._delivery_diagnostics_path,
                        maxBytes=1_000_000,
                        backupCount=2,
                        encoding="utf-8",
                    )
                    self._delivery_diagnostics_handler.setFormatter(logging.Formatter("%(message)s"))
                record = logging.LogRecord(
                    "agent.delivery",
                    logging.WARNING,
                    __file__,
                    0,
                    line,
                    (),
                    None,
                )
                self._delivery_diagnostics_handler.emit(record)
                self._delivery_diagnostics_handler.flush()
        except OSError:
            logger.error("Could not persist delivery diagnostic (category=log_io_error)")
        logger.warning("HTTP delivery failure %s", line)

    def _safe_request_id(self, response: httpx.Response | None) -> str | None:
        if response is None:
            return None
        sensitive_values = (
            self._device_token,
            self._agent_token or None,
            self._read_secret_file(self.enrollment_code_path),
        )
        for header in ("x-request-id", "x-correlation-id", "request-id"):
            value = response.headers.get(header, "").strip()
            if not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}",
                value,
            ):
                continue
            normalized = value.casefold()
            if any(
                secret and (normalized in secret.casefold() or secret.casefold() in normalized)
                for secret in sensitive_values
            ):
                continue
            return value
        return None

    def _log_auth_state_once(self, level: int, message: str, *, status_code: int | None = None) -> None:
        key = (str(self._auth_state), message)
        if self._last_logged_auth_key == key:
            return
        self._last_logged_auth_key = key
        extra: dict[str, Any] = {"event_type": "device_auth", "auth_state": str(self._auth_state)}
        if status_code is not None:
            extra["status_code"] = status_code
        logger.log(level, message, extra=extra)

    def _read_secret_file(self, path: Path) -> str | None:
        try:
            if not path.exists():
                return None
            value = path.read_text(encoding="utf-8").strip()
            return value or None
        except OSError:
            return None

    def _load_device_token(self) -> None:
        token = self._read_secret_file(self.device_token_path)
        if token:
            self._device_token = token
            if self._auth_state == AgentAuthState.UNENROLLED:
                self._auth_state = AgentAuthState.AUTHENTICATED
                self._auth_diagnostic = "Device token loaded."
        elif self._device_token is None and self.enrollment_code_path.exists():
            self._auth_state = AgentAuthState.ENROLLING
            self._auth_diagnostic = "Enrollment code found; awaiting exchange."

    def load_persisted_device_token(self) -> bool:
        """Reload a persisted token before lifecycle registration attempts."""
        self.sync_credentials_from_disk()
        return bool(self._device_token or self._agent_token)

    def sync_credentials_from_disk(self) -> bool:
        """Detect newly written device.token or enrollment.code files and clear stale failure latches."""
        changed = False
        code = self._read_secret_file(self.enrollment_code_path)
        code_digest = _secret_digest(code)
        fresh_code_present = bool(code and code_digest != self._failed_code_digest)

        if fresh_code_present:
            if (
                self._device_token is not None
                or self._auth_blocked
                or self._auth_state in {AgentAuthState.UNENROLLED, AgentAuthState.AUTH_FAILED}
            ):
                self._device_token = None
                self._auth_blocked = False
                self._unauthenticated_probe_attempted = False
                self._recoverable_failures = 0
                self._next_retry_at = 0.0
                self._auth_state = AgentAuthState.ENROLLING
                self._auth_diagnostic = "New enrollment code detected; ready to enroll."
                self._last_logged_auth_key = None
                changed = True
            return changed

        token = self._read_secret_file(self.device_token_path)
        token_digest = _secret_digest(token)
        if (
            token
            and token_digest != _secret_digest(self._device_token)
            and token_digest != self._failed_token_digest
        ):
            self._device_token = token
            self._failed_token_digest = None
            self._auth_blocked = False
            self._recoverable_failures = 0
            self._next_retry_at = 0.0
            self._auth_state = AgentAuthState.AUTHENTICATED
            self._auth_diagnostic = "Updated device credential loaded."
            self._last_logged_auth_key = None
            changed = True
        elif not token and self._device_token is not None and not self.device_token_path.exists():
            self._device_token = None
            changed = True
        return changed

    def _record_recoverable_failure(self, diagnostic: str) -> None:
        idx = min(self._recoverable_failures, len(self._backoff_schedule) - 1)
        delay = self._backoff_schedule[idx]
        self._recoverable_failures += 1
        self._next_retry_at = time.monotonic() + delay
        self._auth_state = AgentAuthState.BACKEND_UNAVAILABLE
        self._auth_diagnostic = diagnostic
        self._log_auth_state_once(logging.WARNING, diagnostic)

    def _record_recoverable_success(self, *, device_authenticated: bool = False) -> None:
        self._recoverable_failures = 0
        self._next_retry_at = 0.0
        if device_authenticated and (self._device_token or self._agent_token or self._legacy_registered) and not self._auth_blocked:
            self._auth_state = AgentAuthState.AUTHENTICATED
            self._auth_diagnostic = "Authenticated with backend."

    def should_wait_for_backoff(self) -> bool:
        return self._auth_state == AgentAuthState.BACKEND_UNAVAILABLE and time.monotonic() < self._next_retry_at

    def _latch_auth_failure(
        self,
        diagnostic: str,
        *,
        status_code: int | None = None,
        token: str | None = None,
        code: str | None = None,
        unenrolled: bool = False,
    ) -> None:
        if token:
            self._failed_token_digest = _secret_digest(token)
        if code:
            self._failed_code_digest = _secret_digest(code)
        self._auth_blocked = True
        self._legacy_registered = False
        self._auth_state = AgentAuthState.UNENROLLED if unenrolled else AgentAuthState.AUTH_FAILED
        self._auth_diagnostic = diagnostic
        self._log_auth_state_once(logging.WARNING, diagnostic, status_code=status_code)

    def _persist_device_token(self, raw_token: str) -> bool:
        try:
            write_restricted_secret_file(self.device_token_path, raw_token)
            return True
        except OSError:
            logger.warning("Device token could not be persisted", extra={"event_type": "device_auth"})
            return False

    def _set_device_token(self, raw_token: str | None) -> bool:
        if not raw_token:
            return False
        if not self._persist_device_token(raw_token):
            return False
        self._device_token = raw_token
        self._failed_token_digest = None
        self._auth_blocked = False
        self._record_recoverable_success()
        self._auth_state = AgentAuthState.AUTHENTICATED
        self._auth_diagnostic = "Device token stored securely."
        self._last_logged_auth_key = None
        return True

    def _device_headers(self) -> dict[str, str]:
        if self._device_token:
            return {"X-Device-Token": self._device_token}
        if self._agent_token:
            return {"X-SmartLab-Agent-Token": self._agent_token}
        return {}

    def _record_registration_token(self, response: httpx.Response) -> bool:
        if not response.request.url.path.endswith("/api/v1/devices/register"):
            return True
        try:
            raw_token = response.json().get("device_token")
        except (ValueError, AttributeError):
            return True
        if isinstance(raw_token, str) and raw_token:
            return self._set_device_token(raw_token)
        return True

    def _exchange_enrollment_code(self, device_id: str, lab_name: str | None = None) -> bool:
        try:
            code = self.enrollment_code_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return False
        except OSError:
            self._latch_auth_failure("Enrollment code file could not be read.")
            return False
        if not code:
            self._latch_auth_failure("Enrollment code file is empty.", code=code)
            return False
        if _secret_digest(code) == self._failed_code_digest:
            return False
        if not backend_url_uses_secure_transport(self.base_url):
            self._latch_auth_failure("Workstation enrollment requires HTTPS outside loopback.", code=code)
            return False

        self._auth_state = AgentAuthState.ENROLLING
        self._auth_diagnostic = "Exchanging one-time enrollment code."
        exchange_payload: dict[str, str] = {"enrollment_code": code}
        if lab_name:
            exchange_payload["lab_name"] = lab_name
        try:
            response = self._client.post(
                f"{self.base_url}/api/v1/workstation-enrollments/{quote(device_id, safe='')}/exchange",
                json=exchange_payload,
            )
            self._last_status_code = response.status_code
        except (httpx.HTTPError, OSError):
            self._record_recoverable_failure("Backend unavailable during workstation enrollment exchange; backing off.")
            return False
        if response.status_code >= 500:
            self._record_recoverable_failure(
                f"Backend error ({response.status_code}) during workstation enrollment exchange; backing off."
            )
            return False
        if response.status_code != 200:
            self._latch_auth_failure(
                f"Workstation enrollment exchange rejected (HTTP {response.status_code}); issue a new code in Workstations.",
                status_code=response.status_code,
                code=code,
            )
            return False
        try:
            raw_token = response.json().get("device_token")
        except (ValueError, AttributeError):
            self._latch_auth_failure("Workstation enrollment response was invalid.", code=code)
            return False
        if not isinstance(raw_token, str) or not raw_token:
            self._latch_auth_failure("Workstation enrollment response omitted the device credential.", code=code)
            return False
        if not self._set_device_token(raw_token):
            return False
        self._failed_code_digest = None
        try:
            self.enrollment_code_path.unlink()
        except OSError:
            logger.warning("Consumed enrollment code file could not be removed", extra={"event_type": "device_auth"})
        return True

    def _confirm_enrollment(self, device_id: str) -> bool:
        if not backend_url_uses_secure_transport(self.base_url):
            self._latch_auth_failure("Workstation enrollment confirmation requires HTTPS outside loopback.")
            return False
        path = f"/api/v1/workstation-enrollments/{quote(device_id, safe='')}/confirm"
        try:
            response = self._client.post(
                f"{self.base_url}{path}",
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
        except (httpx.HTTPError, OSError):
            self._log_delivery_failure("POST", path, None)
            self._record_recoverable_failure("Backend unavailable during enrollment confirmation; backing off.")
            return False
        if response.status_code == 404:
            self._record_recoverable_success()
            logger.warning(
                "Backend does not support enrollment confirmation; continuing registration",
                extra={"event_type": "device_auth"},
            )
            return True
        if response.status_code != 200:
            self._log_delivery_failure("POST", path, response.status_code, response)
        if response.status_code in _AUTH_REJECTION_CODES:
            self._latch_auth_failure(
                f"Device credential rejected during confirmation (HTTP {response.status_code}); re-enrollment required.",
                status_code=response.status_code,
                token=self._device_token,
            )
            return False
        if response.status_code >= 500:
            self._record_recoverable_failure(
                f"Backend error ({response.status_code}) during enrollment confirmation; backing off."
            )
            return False
        if response.status_code != 200:
            logger.warning(
                "Workstation enrollment confirmation rejected with status %d",
                response.status_code,
                extra={"event_type": "device_auth", "status_code": response.status_code},
            )
            return False
        self._record_recoverable_success()
        self._auth_state = AgentAuthState.AUTHENTICATED
        self._auth_diagnostic = "Authenticated with backend."
        return True

    def close(self) -> None:
        self._client.close()
        with self._delivery_diagnostics_lock:
            if self._delivery_diagnostics_handler is not None:
                try:
                    self._delivery_diagnostics_handler.close()
                except OSError:
                    logger.error("Could not close delivery diagnostic log (category=log_io_error)")
                self._delivery_diagnostics_handler = None

    def _post(
        self,
        path: str,
        payload: dict[str, Any],
        event_type: str,
        buffer_on_failure: bool = True,
        include_event_id: bool = True,
    ) -> bool:
        self._last_status_code = None
        is_device_protected = event_type not in _DEVICE_AUTH_EXEMPT_EVENTS
        if include_event_id:
            payload.setdefault("event_id", str(uuid4()))
        if not backend_url_uses_secure_transport(self.base_url):
            if (
                buffer_on_failure
                and event_type == "telemetry"
                and not self.buffer.append(event_type, payload)
            ):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            self._latch_auth_failure("Backend requests require HTTPS outside loopback.")
            return False
        if is_device_protected and self._auth_blocked:
            if (
                buffer_on_failure
                and event_type == "telemetry"
                and not self.buffer.append(event_type, payload)
            ):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return False
        try:
            response = self._client.post(
                f"{self.base_url}{path}",
                json=payload,
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
            if not self._record_registration_token(response):
                return False
            response.raise_for_status()
            if path.endswith("/api/v1/devices/register") and not self._device_token:
                self._legacy_registered = True
                self._auth_state = AgentAuthState.AUTHENTICATED
                self._auth_diagnostic = "Registered with backend."
            self._record_recoverable_success(device_authenticated=is_device_protected)
            return True
        except httpx.HTTPStatusError as e:
            self._last_status_code = e.response.status_code
            self._log_delivery_failure("POST", path, e.response.status_code, e.response)
            if is_device_protected and e.response.status_code in _AUTH_REJECTION_CODES:
                unenrolled = not self._device_token and event_type == "device_registration"
                message = (
                    "Workstation requires enrollment (missing or unauthorized credential); stopping protected requests."
                    if unenrolled
                    else f"Device authentication failed (HTTP {e.response.status_code}) on {event_type}; stopping protected requests."
                )
                self._latch_auth_failure(
                    message,
                    status_code=e.response.status_code,
                    token=self._device_token,
                    unenrolled=unenrolled,
                )
                return False
            if is_device_protected and (
                e.response.status_code in {408, 425, 429} or e.response.status_code >= 500
            ):
                self._record_recoverable_failure(
                    f"Backend returned HTTP {e.response.status_code} during {event_type}; retrying."
                )
            if (
                buffer_on_failure
                and e.response.status_code not in _PERMANENT_CLIENT_ERRORS
                and not (e.response.status_code == 409 and event_type in {"shutdown_event", "command_result"})
                and not self.buffer.append(event_type, payload)
            ):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return False
        except (httpx.HTTPError, OSError):
            self._log_delivery_failure("POST", path, None)
            if is_device_protected:
                self._record_recoverable_failure(
                    f"Backend unavailable during {event_type}; retrying."
                )
            if buffer_on_failure and not self.buffer.append(event_type, payload):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return False

    def register_device(self, payload: dict[str, Any]) -> bool:
        self.sync_credentials_from_disk()
        if self._auth_blocked:
            return False
        if self.should_wait_for_backoff():
            return False

        device_id = str(payload.get("device_id", "")).strip()
        lab_name = str(payload.get("lab_name", "")).strip() or None
        if not self._device_token and not self._agent_token and device_id:
            if self._exchange_enrollment_code(device_id, lab_name=lab_name):
                if not self._confirm_enrollment(device_id):
                    return False
            elif self.enrollment_code_path.exists():
                return False
            elif self._unauthenticated_probe_attempted:
                self._latch_auth_failure(
                    "Device token missing; workstation requires enrollment.",
                    unenrolled=True,
                )
                return False
            else:
                self._unauthenticated_probe_attempted = True
        elif self._device_token and device_id:
            if not self._confirm_enrollment(device_id):
                return False

        registered = self._post(
            "/api/v1/devices/register",
            payload,
            "device_registration",
            buffer_on_failure=False,
        )
        if not registered and not self._auth_blocked and self._last_status_code in {None, 500, 502, 503, 504}:
            if not self._device_token and not self.enrollment_code_path.exists():
                self._unauthenticated_probe_attempted = False
            self._record_recoverable_failure("Backend unavailable during device registration; backing off.")
        return registered

    def send_heartbeat(self, payload: dict[str, Any]) -> bool:
        """Sends dedicated lightweight workstation heartbeat. Ephemeral: does not buffer on failure."""
        clean_payload = {k: v for k, v in payload.items() if k != "event_id"}
        device_id = clean_payload.get("device_id", "PC-01")
        return self._post(
            f"/api/v1/devices/{device_id}/heartbeat",
            clean_payload,
            "heartbeat",
            buffer_on_failure=False,
            include_event_id=False,
        )

    def send_telemetry(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/telemetry", payload, "telemetry")

    def send_activity(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/activity", payload, "activity")

    def send_application_session(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/application-sessions", payload, "application_session")

    def fetch_restricted_applications(self) -> list[dict[str, str]] | None:
        if self._auth_blocked:
            return None
        path = "/api/v1/security/restricted-applications/effective"
        if not backend_url_uses_secure_transport(self.base_url):
            self._latch_auth_failure("Backend requests require HTTPS outside loopback.")
            return None
        try:
            response = self._client.get(
                f"{self.base_url}{path}",
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                raise ValueError("Invalid restricted-application response")
            items = [
                {"policy_id": item["policy_id"], "process_name": item["process_name"]}
                for item in payload["items"]
                if isinstance(item, dict)
                and isinstance(item.get("policy_id"), str)
                and isinstance(item.get("process_name"), str)
                and item["process_name"].strip()
            ]
            self._restricted_applications_cache = items
            self._write_restricted_applications_cache(items)
            self._record_recoverable_success(device_authenticated=True)
            return [item.copy() for item in items]
        except httpx.HTTPStatusError as exc:
            self._last_status_code = exc.response.status_code
            self._log_delivery_failure("GET", path, exc.response.status_code, exc.response)
            if exc.response.status_code in _AUTH_REJECTION_CODES:
                self._latch_auth_failure(
                    f"Device authentication failed (HTTP {exc.response.status_code}) on restricted-application policy fetch; stopping protected requests.",
                    status_code=exc.response.status_code,
                    token=self._device_token,
                )
                return None
            if exc.response.status_code in {408, 425, 429} or exc.response.status_code >= 500:
                self._record_recoverable_failure("Backend unavailable during restricted-application policy fetch; using cached policy.")
                return self.cached_restricted_applications
            return None
        except (httpx.HTTPError, OSError):
            self._log_delivery_failure("GET", path, None)
            self._record_recoverable_failure("Backend unavailable during restricted-application policy fetch; using cached policy.")
            return self.cached_restricted_applications
        except (ValueError, KeyError, TypeError):
            logger.warning("Backend returned an invalid restricted-application policy list")
            return self.cached_restricted_applications

    @property
    def cached_restricted_applications(self) -> list[dict[str, str]]:
        return [item.copy() for item in self._restricted_applications_cache]

    def _read_restricted_applications_cache(self) -> list[dict[str, str]]:
        try:
            raw_items = json.loads(self.restricted_applications_cache_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError):
            logger.warning("Restricted-application policy cache could not be read")
            return []
        if not isinstance(raw_items, list):
            logger.warning("Restricted-application policy cache has an invalid format")
            return []
        return [
            {"policy_id": item["policy_id"], "process_name": item["process_name"].strip().lower()}
            for item in raw_items
            if isinstance(item, dict)
            and isinstance(item.get("policy_id"), str)
            and isinstance(item.get("process_name"), str)
            and item["process_name"].strip()
        ]

    def _write_restricted_applications_cache(self, items: list[dict[str, str]]) -> None:
        temporary_path = self.restricted_applications_cache_path.with_suffix(".tmp")
        try:
            self.restricted_applications_cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path.write_text(json.dumps(items, separators=(",", ":")), encoding="utf-8")
            os.replace(temporary_path, self.restricted_applications_cache_path)
        except OSError:
            logger.warning("Restricted-application policy cache could not be persisted")
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Temporary restricted-application policy cache could not be removed")

    def send_security_event(self, payload: dict[str, Any]) -> bool:
        if "kind" in payload and "device_id" in payload:
            device = quote(payload["device_id"], safe="")
            return self._post(
                f"/api/v1/agent/{device}/security-events",
                payload,
                "workstation_security_event",
            )
        return self._post("/api/v1/security/events", payload, "security_event")

    def send_web_activity(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/web-activity", payload, "web_activity")

    def send_file_activity(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/file-activity", payload, "file_activity")

    def send_presence_diagnostics(self, payload: dict[str, Any]) -> bool:
        """Sends metadata-only presence diagnostics report. Never buffers on failure (ephemeral)."""
        clean_payload = {k: v for k, v in payload.items() if k != "event_id"}
        return self._post(
            "/api/v1/diagnostics/presence",
            clean_payload,
            "presence_diagnostics",
            buffer_on_failure=False,
            include_event_id=False,
        )

    def control_snapshot(self, device_id: str, event_id: str | None) -> dict[str, Any] | None:
        if self._auth_blocked or not backend_url_uses_secure_transport(self.base_url):
            return None
        path = f"/api/v1/agent/{quote(device_id, safe='')}/control"
        try:
            response = self._client.get(
                f"{self.base_url}{path}",
                params={"event_id": event_id} if event_id else None,
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                return None
            self._write_control_snapshot_cache(result)
            self._record_recoverable_success(device_authenticated=True)
            return result
        except httpx.HTTPStatusError as exc:
            self._last_status_code = exc.response.status_code
            self._log_delivery_failure("GET", path, exc.response.status_code, exc.response)
            if exc.response.status_code in _AUTH_REJECTION_CODES:
                self._latch_auth_failure(
                    f"Device authentication failed (HTTP {exc.response.status_code}) on control snapshot; stopping protected requests.",
                    status_code=exc.response.status_code,
                    token=self._device_token,
                )
            elif exc.response.status_code in {408, 425, 429} or exc.response.status_code >= 500:
                self._record_recoverable_failure("Backend unavailable during control snapshot fetch; retrying.")
            return None
        except (httpx.HTTPError, OSError, ValueError):
            self._log_delivery_failure("GET", path, None)
            self._record_recoverable_failure("Backend unavailable during control snapshot fetch; retrying.")
            return None

    def cached_control_snapshot(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.control_snapshot_cache_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _write_control_snapshot_cache(self, control: dict[str, Any]) -> None:
        sanitized = {
            "restrictions": control.get("restrictions"),
            "policy": control.get("policy"),
            "exam_mode": bool(control.get("exam_mode")),
        }
        tmp_path = self.control_snapshot_cache_path.with_suffix(".tmp")
        try:
            self.control_snapshot_cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text(json.dumps(sanitized, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp_path, self.control_snapshot_cache_path)
        except OSError:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _agent_call(self, method: str, device_id: str, suffix: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Direct, unbuffered call: interactive features need an answer now or a clear failure."""
        if self._auth_blocked or not backend_url_uses_secure_transport(self.base_url):
            return None
        path = f"/api/v1/agent/{quote(device_id, safe='')}{suffix}"
        try:
            response = self._client.request(
                method,
                f"{self.base_url}{path}",
                json=payload,
                headers=self._device_headers(),
            )
            response.raise_for_status()
            result = response.json()
            return result if isinstance(result, dict) else {}
        except (httpx.HTTPError, OSError, ValueError):
            return None

    @property
    def last_status_code(self) -> int | None:
        return self._last_status_code

    def command_result(self, device_id: str, command_id: str, status: str, result: str | None = None) -> bool:
        suffix = f"/commands/{quote(command_id, safe='')}/result"
        path = f"/api/v1/agent/{quote(device_id, safe='')}{suffix}"
        wire_payload = {"status": status, "result": (result or "")[:255] or None}
        if self._post(path, wire_payload, "command_result", buffer_on_failure=False, include_event_id=False):
            return True
        if (
            self._last_status_code not in _PERMANENT_CLIENT_ERRORS
            and self._last_status_code not in {404, 409}
        ):
            buffered_payload = {"device_id": device_id, "command_id": command_id, **wire_payload}
            if not self.buffer.append("command_result", buffered_payload):
                logger.error("Event buffer is full", extra={"event_type": "command_result"})
        return False

    def raise_hand(self, device_id: str, windows_user: str | None, message: str | None) -> dict[str, Any] | None:
        return self._agent_call("POST", device_id, "/help-requests", {"windows_user": windows_user, "message": message})

    def hand_status(self, device_id: str) -> dict[str, Any] | None:
        return self._agent_call("GET", device_id, "/help-requests/current")

    def lower_hand(self, device_id: str) -> dict[str, Any] | None:
        return self._agent_call("DELETE", device_id, "/help-requests/current")

    def send_vision(self, device_id: str, payload: dict[str, Any]) -> bool:
        return self._agent_call("POST", device_id, "/vision", payload) is not None

    def create_admin_access_attempt(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/admin/access-attempt", payload, "admin_access_attempt")

    def cancel_admin_access_attempt(self, event_id: str) -> bool:
        return self._post(f"/api/v1/admin/access-attempt/{event_id}/cancel", {}, "admin_access_cancel", buffer_on_failure=False)

    def admin_login(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        return self._request("POST", "/api/v1/auth/admin/login", payload, "admin_login", buffer_on_failure=False)

    def admin_logout(self, access_token: str) -> bool:
        """Revoke a native administrator session using its in-memory Bearer token."""
        if not access_token:
            logger.warning("Administrator logout cannot be verified without a session token")
            return False
        if not backend_url_uses_secure_transport(self.base_url):
            logger.warning("Administrator logout refused because the backend transport is insecure")
            return False

        try:
            response = self._client.post(
                f"{self.base_url}/api/v1/auth/admin/logout",
                json={},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            self._last_status_code = response.status_code
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            self._last_status_code = exc.response.status_code
            logger.warning(
                "Administrator logout was rejected by the backend (HTTP %s)",
                exc.response.status_code,
            )
            return False
        except (httpx.HTTPError, OSError, ValueError) as exc:
            self._last_status_code = None
            logger.warning(
                "Administrator logout could not be verified (%s)",
                type(exc).__name__,
            )
            return False

        if not isinstance(payload, dict) or payload.get("status") != "LOGGED_OUT":
            logger.warning("Administrator logout returned an unexpected response")
            return False
        return True

    def admin_session_valid(self, access_token: str) -> bool:
        return self._admin_session_request("GET", "/api/v1/auth/admin/session", access_token)

    def _admin_session_request(self, method: str, path: str, access_token: str) -> bool:
        if not access_token or not backend_url_uses_secure_transport(self.base_url):
            return False
        try:
            response = self._client.request(
                method, f"{self.base_url}{path}", headers={"Authorization": f"Bearer {access_token}"},
            )
            return response.is_success
        except (httpx.HTTPError, OSError):
            return False

    def start_device_session(self, payload: dict[str, Any]) -> str | None:
        payload.setdefault("event_id", str(uuid4()))
        response = self._request("POST", "/api/v1/device-sessions", payload, "device_session_start")
        return response.get("session_id") if response else None

    def end_device_session(self, session_id: str, payload: dict[str, Any]) -> bool:
        return self._post(f"/api/v1/device-sessions/{session_id}/end", {"session_id": session_id, **payload}, "device_session_end")

    def send_shutdown_event(self, payload: dict[str, Any]) -> bool:
        device_id = str(payload.get("device_id") or "").strip()
        if device_id:
            return self._post(
                f"/api/v1/agent/{quote(device_id, safe='')}/shutdown",
                payload,
                "shutdown_event",
            )
        return self._post("/api/v1/shutdown-events", payload, "shutdown_event")

    def send_decision(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/decisions", payload, "decision")

    def post(self, path: str, json: dict[str, Any] | None = None, **kwargs: Any) -> bool:
        """Convenience method matching standard HTTP client conventions."""
        payload = json or {}
        event_type = path.strip("/").replace("/", "_").replace("-", "_")
        return self._post(path, payload, event_type)

    def _request(self, method: str, path: str, payload: dict[str, Any], event_type: str, buffer_on_failure: bool = True) -> dict[str, Any] | None:
        self._last_status_code = None
        is_device_protected = event_type not in _DEVICE_AUTH_EXEMPT_EVENTS
        if not backend_url_uses_secure_transport(self.base_url):
            self._latch_auth_failure("Backend requests require HTTPS outside loopback.")
            return None
        if is_device_protected and self._auth_blocked:
            return None
        payload.setdefault("event_id", str(uuid4()))
        try:
            response = self._client.request(
                method,
                f"{self.base_url}{path}",
                json=payload,
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
            if not self._record_registration_token(response):
                return None
            response.raise_for_status()
            self._record_recoverable_success()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._last_status_code = e.response.status_code
            self._log_delivery_failure(method, path, e.response.status_code, e.response)
            if is_device_protected and e.response.status_code in _AUTH_REJECTION_CODES:
                self._latch_auth_failure(
                    f"Device authentication failed (HTTP {e.response.status_code}) on {event_type}; stopping protected requests.",
                    status_code=e.response.status_code,
                    token=self._device_token,
                )
                return None
            if (
                buffer_on_failure
                and e.response.status_code not in _PERMANENT_CLIENT_ERRORS
                and not (e.response.status_code == 409 and event_type in {"shutdown_event", "command_result"})
                and not self.buffer.append(event_type, payload)
            ):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return None
        except (httpx.HTTPError, OSError):
            self._log_delivery_failure(method, path, None)
            if buffer_on_failure and not self.buffer.append(event_type, payload):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return None

    def flush(self, max_attempts: int = 3, base_delay: float = 0.5) -> int:
        if self._auth_blocked:
            return 0
        events = self.buffer.pending()
        sent = 0
        pending_session_starts = {
            ev.get("payload", {}).get("session_id")
            for ev in events
            if ev.get("event_type") == "device_session_start"
        }
        for event in events:
            if self._auth_blocked:
                return sent
            event_type = event.get("event_type")
            if event_type == "device_registration":
                continue
            path = {
                "telemetry": "/api/v1/telemetry",
                "activity": "/api/v1/activity",
                "application_session": "/api/v1/application-sessions",
                "device_session_start": "/api/v1/device-sessions",
                "web_activity": "/api/v1/web-activity",
                "file_activity": "/api/v1/file-activity",
                "admin_access_attempt": "/api/v1/admin/access-attempt",
                "shutdown_event": "/api/v1/shutdown-events",
                "security_event": "/api/v1/security/events",
                "decision": "/api/v1/decisions",
            }.get(event_type)
            if event_type == "device_session_end":
                path = f"/api/v1/device-sessions/{event['payload']['session_id']}/end"
            if event_type == "command_result" and isinstance(event.get("payload"), dict):
                cmd_device = str(event["payload"].get("device_id") or "").strip()
                cmd_id = str(event["payload"].get("command_id") or "").strip()
                if cmd_device and cmd_id:
                    path = f"/api/v1/agent/{quote(cmd_device, safe='')}/commands/{quote(cmd_id, safe='')}/result"
            if event_type == "shutdown_event" and isinstance(event.get("payload"), dict):
                device_id = str(event["payload"].get("device_id") or "").strip()
                if device_id:
                    path = f"/api/v1/agent/{quote(device_id, safe='')}/shutdown"
            if event_type == "workstation_security_event" or (
                event_type == "security_event"
                and isinstance(event.get("payload"), dict)
                and "kind" in event["payload"]
                and "device_id" in event["payload"]
            ):
                path = f"/api/v1/agent/{quote(event['payload']['device_id'], safe='')}/security-events"
            if path is None:
                continue
            for attempt in range(max_attempts):
                payload = dict(event["payload"])
                if event_type == "activity":
                    payload["replayed"] = True
                if event_type == "device_session_end":
                    payload = {key: value for key, value in payload.items() if key != "session_id"}
                if event_type == "command_result":
                    payload = {"status": payload.get("status"), "result": payload.get("result")}
                if event_type == "device_session_start":
                    success = self._request("POST", path, payload, event_type, buffer_on_failure=False) is not None
                else:
                    success = self._post(
                        path,
                        payload,
                        event_type,
                        buffer_on_failure=False,
                        include_event_id=(event_type != "command_result"),
                    )
                if success:
                    sent += 1
                    self.buffer.remove(event.get("event_id", ""))
                    if event_type == "device_session_start":
                        pending_session_starts.discard(event.get("payload", {}).get("session_id"))
                    break
                if self._last_status_code in _AUTH_REJECTION_CODES or self._auth_blocked:
                    # Do not delete buffered events or replay further on 401/403; wait for valid re-enrollment.
                    return sent
                session_ref = event.get("payload", {}).get("device_session_id") or event.get("payload", {}).get("session_id")
                unrecoverable_conflict = self._last_status_code == 409
                unrecoverable_404 = (
                    self._last_status_code == 404
                    and (
                        (event_type in {"web_activity", "file_activity", "device_session_end"} and session_ref not in pending_session_starts)
                        or event_type in {"command_result", "shutdown_event"}
                    )
                )
                if self._last_status_code in _PERMANENT_CLIENT_ERRORS or unrecoverable_conflict or unrecoverable_404:
                    logger.warning(
                        "Dropping permanently rejected buffered %s event %s (status=%d)",
                        event_type,
                        event.get("event_id", ""),
                        self._last_status_code,
                    )
                    self.buffer.remove(event.get("event_id", ""))
                    break
                if attempt < max_attempts - 1:
                    time.sleep(base_delay * (2**attempt))
            else:
                return sent
        return sent
