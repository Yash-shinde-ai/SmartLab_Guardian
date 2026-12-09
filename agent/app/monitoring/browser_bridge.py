from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import threading
from typing import Any, Callable

from .web_activity import BrowserSessionReconciler

logger = logging.getLogger("agent.monitoring.browser_bridge")

MAX_BRIDGE_BODY_BYTES = 65536


def _origin_allowed(origin: str | None) -> bool:
    if origin is None or origin == "":
        return True
    lowered = origin.strip().lower()
    return lowered.startswith("chrome-extension://") or lowered.startswith("extension://")


def _host_allowed(host: str | None) -> bool:
    if not host:
        return False
    if host.startswith("[::1]"):
        return True
    hostname = host.split(":", 1)[0].strip().lower()
    return hostname in {"127.0.0.1", "localhost"}


class BrowserExtensionBridge:
    """Loopback HTTP server allowing managed browser extensions to push real URL/timing events."""

    def __init__(
        self,
        *,
        port: int = 8765,
        reconciler: BrowserSessionReconciler,
        get_status: Callable[[], dict[str, Any]],
        get_policy: Callable[[], dict[str, Any]],
        on_violation: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self._requested_port = port
        self.port = port
        self.reconciler = reconciler
        self.get_status = get_status
        self.get_policy = get_policy
        self.on_violation = on_violation
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._server is not None:
            return
        bridge = self

        class ReusableThreadingHTTPServer(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                logger.debug(format, *args)

            def _send_json(self, status_code: int, payload: dict[str, Any], origin: str | None) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Vary", "Origin")
                if origin and _origin_allowed(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()
                self.wfile.write(body)

            def _guard_request(self) -> tuple[bool, str | None]:
                origin = self.headers.get("Origin")
                host = self.headers.get("Host")
                if not _host_allowed(host):
                    self._send_json(403, {"detail": "Host not allowed on local extension bridge"}, None)
                    return False, origin
                if not _origin_allowed(origin):
                    self._send_json(403, {"detail": "Origin not allowed on local extension bridge"}, None)
                    return False, origin
                return True, origin

            def _read_json(self, origin: str | None) -> dict[str, Any] | list[Any] | None:
                try:
                    content_length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json(400, {"detail": "Invalid Content-Length header"}, origin)
                    return None
                if content_length <= 0 or content_length > MAX_BRIDGE_BODY_BYTES:
                    status = 413 if content_length > MAX_BRIDGE_BODY_BYTES else 400
                    self._send_json(status, {"detail": "Invalid request body size"}, origin)
                    return None
                raw = self.rfile.read(content_length)
                try:
                    return json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send_json(400, {"detail": "Malformed JSON payload"}, origin)
                    return None

            def do_OPTIONS(self) -> None:  # noqa: N802
                allowed, origin = self._guard_request()
                if not allowed:
                    return
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.send_header("Vary", "Origin")
                if origin and _origin_allowed(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                allowed, origin = self._guard_request()
                if not allowed:
                    return
                path = self.path.split("?", 1)[0]
                if path == "/v1/extension/status":
                    self._send_json(200, bridge.get_status(), origin)
                    return
                if path == "/v1/extension/policy":
                    self._send_json(200, bridge.get_policy(), origin)
                    return
                self._send_json(404, {"detail": "Not found"}, origin)

            def do_POST(self) -> None:  # noqa: N802
                allowed, origin = self._guard_request()
                if not allowed:
                    return
                path = self.path.split("?", 1)[0]
                payload = self._read_json(origin)
                if payload is None:
                    return
                if path == "/v1/extension/events":
                    items = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else [payload]
                    accepted = 0
                    ignored = 0
                    last_visit_id = None
                    for item in items:
                        if not isinstance(item, dict):
                            self._send_json(422, {"detail": "Invalid event object"}, origin)
                            return
                        if not (item.get("domain") or item.get("full_url") or item.get("url")):
                            self._send_json(422, {"detail": "domain or url is required"}, origin)
                            return
                        event = bridge.reconciler.ingest_extension_event(item)
                        if event is None:
                            ignored += 1
                        else:
                            accepted += 1
                            last_visit_id = event.visit_id
                    self._send_json(
                        202,
                        {"status": "accepted" if accepted else "ignored", "accepted": accepted, "ignored": ignored, "visit_id": last_visit_id},
                        origin,
                    )
                    return
                if path == "/v1/extension/violations":
                    if not isinstance(payload, dict) or not str(payload.get("domain") or "").strip():
                        self._send_json(422, {"detail": "domain is required"}, origin)
                        return
                    result = bridge.on_violation(payload)
                    status_code = 409 if result.get("status") == "not_restricted" else 202
                    self._send_json(status_code, result, origin)
                    return
                self._send_json(404, {"detail": "Not found"}, origin)

        server = ReusableThreadingHTTPServer(("127.0.0.1", self._requested_port), Handler)
        self._server = server
        self.port = int(server.server_address[1])
        self._thread = threading.Thread(
            target=server.serve_forever,
            name="smartlab-browser-bridge",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
