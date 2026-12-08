import logging
import time
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx

from .buffer import EventBuffer

logger = logging.getLogger("agent.backend")


class BackendClient:
    def __init__(
        self, base_url: str, buffer: EventBuffer, timeout: float = 5.0, transport: Any = None, *, agent_token: str = "",
        ca_bundle: str = "",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.buffer = buffer
        self.timeout = timeout
        headers = {"X-SmartLab-Agent-Token": agent_token} if agent_token else None
        # A private lab CA (self-hosted HTTPS) is trusted through SMARTLAB_CA_BUNDLE; otherwise the system store.
        verify: Any = ca_bundle or True
        self._client = httpx.Client(
            timeout=timeout, transport=transport, headers=headers, follow_redirects=False, verify=verify,
        )

    def close(self) -> None:
        self._client.close()

    def _post(self, path: str, payload: dict[str, Any], event_type: str, buffer_on_failure: bool = True) -> bool:
        payload.setdefault("event_id", str(uuid4()))
        try:
            response = self._client.post(f"{self.base_url}{path}", json=payload)
            response.raise_for_status()
            return True
        except (httpx.HTTPError, OSError):
            logger.warning("Backend unavailable", extra={"event_type": event_type})
            if buffer_on_failure and not self.buffer.append(event_type, payload):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return False

    def register_device(self, payload: dict[str, Any]) -> bool:
        return self._post("/api/v1/devices/register", payload, "device_registration")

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

    def control_snapshot(self, device_id: str, event_id: str | None) -> dict[str, Any] | None:
        path = f"/api/v1/agent/{quote(device_id, safe='')}/control"
        try:
            response = self._client.get(f"{self.base_url}{path}", params={"event_id": event_id} if event_id else None)
            response.raise_for_status()
            result = response.json()
            return result if isinstance(result, dict) else None
        except (httpx.HTTPError, OSError, ValueError):
            return None

    def send_decision(self, payload: dict[str, Any]) -> bool:
        device = quote(payload["device_id"], safe="")
        return self._post(f"/api/v1/agent/{device}/decisions", payload, "decision", buffer_on_failure=False)

    def send_shutdown_event(self, payload: dict[str, Any]) -> bool:
        device = quote(payload["device_id"], safe="")
        return self._post(f"/api/v1/agent/{device}/shutdown", payload, "shutdown", buffer_on_failure=False)

    def send_security_event(self, payload: dict[str, Any]) -> bool:
        device = quote(payload["device_id"], safe="")
        return self._post(f"/api/v1/agent/{device}/security-events", payload, "security_event")

    def _agent_call(self, method: str, device_id: str, suffix: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Direct, unbuffered call: interactive features need an answer now or a clear failure."""
        path = f"/api/v1/agent/{quote(device_id, safe='')}{suffix}"
        try:
            response = self._client.request(method, f"{self.base_url}{path}", json=payload)
            response.raise_for_status()
            result = response.json()
            return result if isinstance(result, dict) else {}
        except (httpx.HTTPError, OSError, ValueError):
            return None

    def command_result(self, device_id: str, command_id: str, status: str, result: str | None = None) -> bool:
        suffix = f"/commands/{quote(command_id, safe='')}/result"
        return self._agent_call("POST", device_id, suffix, {"status": status, "result": (result or "")[:255] or None}) is not None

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
        return self._admin_session_request("POST", "/api/v1/auth/admin/logout", access_token)

    def admin_session_valid(self, access_token: str) -> bool:
        return self._admin_session_request("GET", "/api/v1/auth/admin/session", access_token)

    def _admin_session_request(self, method: str, path: str, access_token: str) -> bool:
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
        return response.get("session_id") if response else payload.get("session_id")

    def end_device_session(self, session_id: str, payload: dict[str, Any]) -> bool:
        return self._post(f"/api/v1/device-sessions/{session_id}/end", {"session_id": session_id, **payload}, "device_session_end")

    def _request(self, method: str, path: str, payload: dict[str, Any], event_type: str, buffer_on_failure: bool = True) -> dict[str, Any] | None:
        payload.setdefault("event_id", str(uuid4()))
        try:
            response = self._client.request(method, f"{self.base_url}{path}", json=payload)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, OSError):
            if buffer_on_failure and not self.buffer.append(event_type, payload):
                logger.error("Event buffer is full", extra={"event_type": event_type})
            return None

    def flush(self, max_attempts: int = 3, base_delay: float = 0.5) -> int:
        events = self.buffer.pending()
        sent = 0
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
            }.get(event["event_type"])
            if event["event_type"] == "device_session_end":
                path = f"/api/v1/device-sessions/{event['payload']['session_id']}/end"
            if event["event_type"] == "security_event":
                path = f"/api/v1/agent/{quote(event['payload']['device_id'], safe='')}/security-events"
            if path is None:
                continue
            for attempt in range(max_attempts):
                payload = event["payload"]
                if event["event_type"] == "device_session_end":
                    payload = {key: value for key, value in payload.items() if key != "session_id"}
                if event["event_type"] == "device_session_start":
                    success = self._request("POST", path, payload, event["event_type"], buffer_on_failure=False) is not None
                else:
                    success = self._post(path, payload, event["event_type"], buffer_on_failure=False)
                if success:
                    sent += 1
                    self.buffer.remove(event.get("event_id", ""))
                    break
                if attempt < max_attempts - 1:
                    time.sleep(base_delay * (2**attempt))
            else:
                return sent
        return sent
