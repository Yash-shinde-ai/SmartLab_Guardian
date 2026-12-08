r"""IPC client — runs inside the Interactive UI process (Process B).

Connects to the service via:
  1. Named Pipe (Windows with pywin32) — r"\\.\pipe\SmartLabGuardian"
  2. Socket loopback fallback (reads port from tempfile) — for tests/non-Windows

Raises ``ServiceUnavailableError`` if the service is not reachable so the UI
can display an appropriate message instead of silently assuming any auth state.

The client sends a single request and reads a single response per call.
It does NOT cache any authorisation state; every mode/status query goes to
the service, which is the sole authority.
"""

from __future__ import annotations

import json
import os
import socket
import time
from typing import Any

from .protocol import (
    IPCCommand,
    ServiceUnavailableError,
    make_request,
)
from .server import PIPE_CLIENT_ACCESS, PIPE_NAME, SOCKET_PORT_FILE

try:
    import win32pipe  # type: ignore[import]
    import win32file  # type: ignore[import]
    import pywintypes  # type: ignore[import]
    _HAS_WIN32 = True
    _PIPE_EXCEPTIONS = (OSError, pywintypes.error)
except ImportError:
    _HAS_WIN32 = False
    _PIPE_EXCEPTIONS = (OSError,)

_TIMEOUT = 5.0  # seconds


class IPCClient:
    """Send one IPC command to the service and return the parsed response."""

    # ------------------------------------------------------------------
    # Public command methods
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_STATUS))

    def get_mode(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_MODE))

    def request_user_mode(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.REQUEST_USER_MODE))

    def request_admin_mode(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.REQUEST_ADMIN_MODE))

    def cancel_admin_mode(self, event_id: str) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.CANCEL_ADMIN_MODE, event_id=event_id))

    def submit_workstation_enrollment_code(self, enrollment_code: str) -> dict[str, Any]:
        """Submit an admin-issued, single-use enrollment code to the local service."""
        return self._call(make_request(
            IPCCommand.SUBMIT_WORKSTATION_ENROLLMENT_CODE,
            enrollment_code=enrollment_code,
        ))

    def logout_admin(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.LOGOUT_ADMIN))

    def get_admin_session(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_ADMIN_SESSION))

    def get_shutdown_warning(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_SHUTDOWN_WARNING))

    def acknowledge_shutdown_warning(self, event_id: str) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.ACK_SHUTDOWN_WARNING, event_id=event_id))

    def cancel_shutdown(self, event_id: str) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.CANCEL_SHUTDOWN, event_id=event_id))

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------

    def raise_hand(self, message: str = "") -> dict[str, Any]:
        return self._call(make_request(IPCCommand.RAISE_HAND, message=message[:200]))

    def cancel_hand(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.CANCEL_HAND))

    def hand_status(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_HAND_STATUS))

    def notifications(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_NOTIFICATIONS))

    def command_done(self, command_id: str, status: str, result: str = "") -> dict[str, Any]:
        return self._call(make_request(IPCCommand.COMMAND_DONE, command_id=command_id, status=status, result=result[:255]))

    def vision_config(self) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.GET_VISION_CONFIG))

    def vision_report(self, observation: dict[str, Any]) -> dict[str, Any]:
        return self._call(make_request(IPCCommand.VISION_REPORT, observation=observation))

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        raw = (json.dumps(request) + "\n").encode("utf-8")
        if _HAS_WIN32:
            return self._call_named_pipe(raw)
        return self._call_socket(raw)

    def _call_named_pipe(self, raw: bytes) -> dict[str, Any]:
        deadline = time.monotonic() + _TIMEOUT
        handle = None
        try:
            while True:
                try:
                    handle = win32file.CreateFile(
                        PIPE_NAME,
                        PIPE_CLIENT_ACCESS,
                        0, None,
                        win32file.OPEN_EXISTING,
                        0, None,
                    )
                    break
                except pywintypes.error as exc:
                    if exc.winerror == 231:  # ERROR_PIPE_BUSY
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise
                        win32pipe.WaitNamedPipe(PIPE_NAME, int(max(0.05, remaining) * 1000))
                    else:
                        raise

            win32pipe.SetNamedPipeHandleState(handle, win32pipe.PIPE_READMODE_MESSAGE, None, None)
            win32file.WriteFile(handle, raw)
            hr, data = win32file.ReadFile(handle, 64 * 1024)
            return json.loads(data.decode("utf-8"))
        except _PIPE_EXCEPTIONS as exc:
            raise ServiceUnavailableError(f"Service pipe unavailable: {exc}") from exc
        finally:
            if handle is not None:
                try:
                    win32file.CloseHandle(handle)
                except Exception:
                    pass

    def _call_socket(self, raw: bytes) -> dict[str, Any]:
        port = _read_socket_port()
        if port is None:
            raise ServiceUnavailableError("Service socket port file not found")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=_TIMEOUT) as s:
                s.sendall(raw)
                buf = b""
                while b"\n" not in buf:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        except (OSError, socket.timeout) as exc:
            raise ServiceUnavailableError(f"Service socket unavailable: {exc}") from exc


# ---------------------------------------------------------------------------
# Socket port helper (shared with server module)
# ---------------------------------------------------------------------------

def _read_socket_port() -> int | None:
    try:
        with open(SOCKET_PORT_FILE, encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None
