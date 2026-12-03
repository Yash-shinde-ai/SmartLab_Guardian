import logging
import os
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from .buffer import EventBuffer

logger = logging.getLogger("agent.backend")


_PERMANENT_CLIENT_ERRORS = {400, 422}


class BackendClient:
    def __init__(
        self,
        base_url: str,
        buffer: EventBuffer,
        timeout: float = 5.0,
        transport: Any = None,
        device_token_path: str | Path | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.buffer = buffer
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout, transport=transport)
        self._last_status_code: int | None = None
        if device_token_path is None:
            token_path = os.getenv("SMARTLAB_DEVICE_TOKEN_PATH")
            device_token_path = token_path if token_path else buffer.path.parent / "device.token"
        self.device_token_path = Path(device_token_path)
        self._device_token: str | None = None
        self._load_device_token()

    def _load_device_token(self) -> None:
        try:
            if self.device_token_path.exists():
                token = self.device_token_path.read_text(encoding="utf-8").strip()
                if token:
                    self._device_token = token
        except OSError:
            self._device_token = None

    def load_persisted_device_token(self) -> bool:
        """Reload a persisted token before lifecycle registration attempts."""
        self._load_device_token()
        return self._device_token is not None

    def _persist_device_token(self, raw_token: str) -> None:
        try:
            self.device_token_path.parent.mkdir(parents=True, exist_ok=True)
            # Restrict the token file to the owning account: os.open 0600 creates
            # an owner read/write-only file descriptor before writing is attempted.
            fd = os.open(
                str(self.device_token_path),
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                0o600,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as token_file:
                token_file.write(raw_token)
            if os.name == "nt":
                os.chmod(str(self.device_token_path), 0o600)
        except OSError:
            logger.warning("Device token could not be persisted", extra={"event_type": "device_auth"})

    def _set_device_token(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        self._device_token = raw_token
        self._persist_device_token(raw_token)

    def _device_headers(self) -> dict[str, str]:
        if self._device_token:
            return {"X-Device-Token": self._device_token}
        return {}

    def _record_registration_token(self, response: httpx.Response) -> None:
        if not response.request.url.path.endswith("/api/v1/devices/register"):
            return
        try:
            raw_token = response.json().get("device_token")
        except (ValueError, AttributeError):
            return
        if isinstance(raw_token, str) and raw_token:
            self._set_device_token(raw_token)

    def close(self) -> None:
        self._client.close()

    def _post(
        self,
        path: str,
        payload: dict[str, Any],
        event_type: str,
        buffer_on_failure: bool = True,
        include_event_id: bool = True,
    ) -> bool:
        self._last_status_code = None
        if include_event_id:
            payload.setdefault("event_id", str(uuid4()))
        try:
            response = self._client.post(
                f"{self.base_url}{path}",
                json=payload,
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
            self._record_registration_token(response)
            response.raise_for_status()
            return True
        except httpx.HTTPStatusError as e:
            self._last_status_code = e.response.status_code
            logger.warning(
                "Request failed with status %d for %s: %s",
                e.response.status_code,
                event_type,
                e.response.text[:200],
                extra={"event_type": event_type, "status_code": e.response.status_code},
            )
            if (
                buffer_on_failure
                and e.response.status_code not in _PERMANENT_CLIENT_ERRORS
                and not self.buffer.append(event_type, payload)
            ):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return False
        except (httpx.HTTPError, OSError):
            logger.warning("Backend unavailable", extra={"event_type": event_type})
            if buffer_on_failure and not self.buffer.append(event_type, payload):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return False

    def register_device(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/devices/register", payload, "device_registration")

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

    def create_admin_access_attempt(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/admin/access-attempt", payload, "admin_access_attempt")

    def cancel_admin_access_attempt(self, event_id: str) -> bool:
        return self._post(f"/api/v1/admin/access-attempt/{event_id}/cancel", {}, "admin_access_cancel", buffer_on_failure=False)

    def admin_login(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        return self._request("POST", "/api/v1/auth/admin/login", payload, "admin_login", buffer_on_failure=False)

    def admin_logout(self, admin_session_id: str) -> bool:
        """Call the backend logout endpoint using the session token stored in the backend.
        Note: the IPC layer only passes the session ID, not the raw token.
        The backend client holds no token; this is a best-effort signal."""
        return self._post("/api/v1/auth/admin/logout", {"admin_session_id": admin_session_id}, "admin_logout", buffer_on_failure=False)

    def start_device_session(self, payload: dict[str, Any]) -> str | None:
        payload.setdefault("event_id", str(uuid4()))
        response = self._request("POST", "/api/v1/device-sessions", payload, "device_session_start")
        return response.get("session_id") if response else None

    def end_device_session(self, session_id: str, payload: dict[str, Any]) -> bool:
        return self._post(f"/api/v1/device-sessions/{session_id}/end", {"session_id": session_id, **payload}, "device_session_end")

    def send_shutdown_event(self, payload: dict[str, Any]) -> bool:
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
        payload.setdefault("event_id", str(uuid4()))
        try:
            response = self._client.request(
                method,
                f"{self.base_url}{path}",
                json=payload,
                headers=self._device_headers(),
            )
            self._last_status_code = response.status_code
            self._record_registration_token(response)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._last_status_code = e.response.status_code
            if (
                buffer_on_failure
                and e.response.status_code not in _PERMANENT_CLIENT_ERRORS
                and not self.buffer.append(event_type, payload)
            ):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return None
        except (httpx.HTTPError, OSError):
            if buffer_on_failure and not self.buffer.append(event_type, payload):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return None

    def flush(self, max_attempts: int = 3, base_delay: float = 0.5) -> int:
        events = self.buffer.pending()
        sent = 0
        pending_session_starts = {
            ev.get("payload", {}).get("session_id")
            for ev in events
            if ev.get("event_type") == "device_session_start"
        }
        for event in events:
            path = {
                "device_registration": "/api/v1/devices/register",
                "telemetry": "/api/v1/telemetry",
                "activity": "/api/v1/activity",
                "application_session": "/api/v1/application-sessions",
                "device_session_start": "/api/v1/device-sessions",
                "web_activity": "/api/v1/web-activity",
                "file_activity": "/api/v1/file-activity",
                "admin_access_attempt": "/api/v1/admin/access-attempt",
                "shutdown_event": "/api/v1/shutdown-events",
                "decision": "/api/v1/decisions",
            }.get(event["event_type"])
            if event["event_type"] == "device_session_end":
                path = f"/api/v1/device-sessions/{event['payload']['session_id']}/end"
            if path is None:
                continue
            for attempt in range(max_attempts):
                payload = dict(event["payload"])
                if event["event_type"] == "activity":
                    payload["replayed"] = True
                if event["event_type"] == "device_session_end":
                    payload = {key: value for key, value in payload.items() if key != "session_id"}
                if event["event_type"] == "device_session_start":
                    success = self._request("POST", path, payload, event["event_type"], buffer_on_failure=False) is not None
                else:
                    success = self._post(path, payload, event["event_type"], buffer_on_failure=False)
                if success:
                    sent += 1
                    self.buffer.remove(event.get("event_id", ""))
                    if event["event_type"] == "device_session_start":
                        pending_session_starts.discard(event.get("payload", {}).get("session_id"))
                    break
                session_ref = event.get("payload", {}).get("device_session_id") or event.get("payload", {}).get("session_id")
                unrecoverable_404 = (
                    self._last_status_code == 404
                    and event["event_type"] in {"web_activity", "file_activity", "device_session_end"}
                    and session_ref not in pending_session_starts
                )
                if self._last_status_code in _PERMANENT_CLIENT_ERRORS or unrecoverable_404:
                    logger.warning(
                        "Dropping permanently rejected buffered %s event %s (status=%d)",
                        event["event_type"],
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
