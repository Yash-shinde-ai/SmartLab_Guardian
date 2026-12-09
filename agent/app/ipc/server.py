r"""IPC server — runs inside the Windows Service (Process A).

Transport preference:
  1. Windows Named Pipe r"\\.\pipe\SmartLabGuardian" with a DACL that allows
     the service account (LocalSystem) and interactive users (BUILTIN\\Users)
     but denies NETWORK access.  Requires pywin32.
  2. Socket-based loopback fallback for non-Windows and test environments.
     The listening port is written to a tempfile so the client can find it.

The server runs in a daemon thread.  Each accepted connection is handled in
its own thread so a slow UI does not block the monitoring loop.

Security rules enforced here:
  • Only whitelisted IPCCommand values are accepted.
  • Privileged commands track server-issued event IDs and strip forged trust claims.
  • No client-supplied trust claims (is_admin, role, mode) are honoured.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import tempfile
import threading
from collections.abc import Callable
from typing import Any

from .protocol import (
    IPCCommand,
    IPCError,
    ServiceUnavailableError,
    error_response,
    ok_response,
)

logger = logging.getLogger("agent.ipc.server")

# Pipe / socket name / path
PIPE_NAME = r"\\.\pipe\SmartLabGuardian"
SOCKET_PORT_FILE = os.path.join(tempfile.gettempdir(), "smartlab_guardian_ipc.port")

try:
    import win32api
    import win32pipe      # type: ignore[import]
    import win32file      # type: ignore[import]
    import win32security  # type: ignore[import]
    import ntsecuritycon  # type: ignore[import]
    PIPE_CLIENT_ACCESS = (
        ntsecuritycon.FILE_READ_DATA | ntsecuritycon.FILE_WRITE_DATA
        | ntsecuritycon.FILE_WRITE_ATTRIBUTES | ntsecuritycon.SYNCHRONIZE
    )
    _HAS_WIN32 = True
except ImportError:
    _HAS_WIN32 = False
    PIPE_CLIENT_ACCESS = 0


# ---------------------------------------------------------------------------
# Dispatch table type
# ---------------------------------------------------------------------------

CommandHandler = Callable[[dict[str, Any]], dict[str, Any]]


# ---------------------------------------------------------------------------
# IPC Server
# ---------------------------------------------------------------------------

class IPCServer:
    """Dispatch IPC commands issued by the interactive UI to AgentCore callbacks.

    Parameters
    ----------
    handlers:
        Mapping of IPCCommand → callable(request_dict) → response_data_dict.
        Missing commands receive INVALID_COMMAND automatically.
    """

    def __init__(self, handlers: dict[IPCCommand, CommandHandler]) -> None:
        self._handlers = handlers
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        # Track pending admin event IDs issued by this service session
        self._pending_event_ids: set[str] = set()
        self._pending_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def register_pending_event(self, event_id: str) -> None:
        """Record an admin event_id that was legitimately issued by this service."""
        with self._pending_lock:
            self._pending_event_ids.add(event_id)

    def consume_pending_event(self, event_id: str) -> bool:
        """Return True and remove event_id if it was previously registered."""
        with self._pending_lock:
            if event_id in self._pending_event_ids:
                self._pending_event_ids.discard(event_id)
                return True
            return False

    def start(self) -> None:
        self._stop_event.clear()
        if _HAS_WIN32:
            target = self._serve_named_pipe
        else:
            target = self._serve_socket
        self._thread = threading.Thread(target=target, daemon=True, name="ipc-server")
        self._thread.start()
        logger.info("IPC server started (%s)", "named pipe" if _HAS_WIN32 else "socket")

    def stop(self) -> None:
        self._stop_event.set()
        # Unblock the accept loop with a quick self-connection and never treat it as an error
        if _HAS_WIN32:
            try:
                handle = win32file.CreateFile(PIPE_NAME, PIPE_CLIENT_ACCESS, 0, None, win32file.OPEN_EXISTING, 0, None)
                win32file.WriteFile(handle, (json.dumps({"cmd": str(IPCCommand.GET_STATUS)}) + "\n").encode("utf-8"))
                handle.Close()
            except Exception:
                pass
        else:
            try:
                port = _read_socket_port()
                if port:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        pass
            except OSError:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None

    # ------------------------------------------------------------------
    # Named pipe transport (Windows)
    # ------------------------------------------------------------------

    def _serve_named_pipe(self) -> None:
        PIPE_BUFFER = 64 * 1024
        DACL = _build_pipe_dacl()
        while not self._stop_event.is_set():
            handle = None
            try:
                sa = win32security.SECURITY_ATTRIBUTES()
                sa.SECURITY_DESCRIPTOR = DACL
                handle = win32pipe.CreateNamedPipe(
                    PIPE_NAME,
                    win32pipe.PIPE_ACCESS_DUPLEX,
                    win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_WAIT,
                    win32pipe.PIPE_UNLIMITED_INSTANCES,
                    PIPE_BUFFER, PIPE_BUFFER,
                    0,  # default timeout
                    sa,
                )
                win32pipe.ConnectNamedPipe(handle, None)
            except Exception as exc:
                if handle is not None:
                    try:
                        win32file.CloseHandle(handle)
                    except Exception:
                        pass
                if not self._stop_event.is_set():
                    logger.error("Named pipe accept error: %s", exc)
                continue
            if self._stop_event.is_set():
                try:
                    win32file.CloseHandle(handle)
                except Exception:
                    pass
                break
            conn_id = id(handle)
            threading.Thread(
                target=self._handle_pipe_connection,
                args=(handle, conn_id),
                daemon=True,
            ).start()

    def _handle_pipe_connection(self, handle: Any, conn_id: int) -> None:
        logger.debug("IPC pipe client connected (conn_id=%s)", conn_id)
        try:
            hr, data = win32file.ReadFile(handle, 64 * 1024)
            response = self._process(data.decode("utf-8", errors="replace"), conn_id)
            resp_bytes = (json.dumps(response) + "\n").encode("utf-8")
            win32file.WriteFile(handle, resp_bytes)
            logger.debug("IPC pipe response written (%d bytes, conn_id=%s)", len(resp_bytes), conn_id)
            try:
                win32file.FlushFileBuffers(handle)
                win32pipe.DisconnectNamedPipe(handle)
            except Exception:
                pass
        except Exception as exc:
            logger.error("Pipe connection error (conn_id=%s): %s", conn_id, exc, exc_info=True)
        finally:
            try:
                win32file.CloseHandle(handle)
            except Exception:
                pass
            logger.debug("IPC pipe connection closed (conn_id=%s)", conn_id)
    # ------------------------------------------------------------------
    # Socket transport (fallback / tests)
    # ------------------------------------------------------------------

    def _serve_socket(self) -> None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", 0))
                srv.listen(5)
                srv.settimeout(1.0)
                port = srv.getsockname()[1]
                _write_socket_port(port)
                logger.info("IPC socket listening on 127.0.0.1:%d", port)
                while not self._stop_event.is_set():
                    try:
                        conn, _ = srv.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                    if self._stop_event.is_set():
                        conn.close()
                        break
                    conn_id = id(conn)
                    threading.Thread(
                        target=self._handle_socket_connection,
                        args=(conn, conn_id),
                        daemon=True,
                    ).start()
        finally:
            _clear_socket_port()

    def _handle_socket_connection(self, conn: socket.socket, conn_id: int) -> None:
        try:
            with conn:
                conn.settimeout(5.0)
                buf = b""
                while b"\n" not in buf:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                line, _ = buf.split(b"\n", 1)
                response = self._process(line.decode("utf-8", errors="replace"), conn_id)
                conn.sendall((json.dumps(response) + "\n").encode())
        except Exception as exc:
            logger.debug("Socket connection error: %s", exc)

    # ------------------------------------------------------------------
    # Command dispatch
    # ------------------------------------------------------------------

    def _process(self, raw: str, conn_id: int) -> dict[str, Any]:
        try:
            request: dict[str, Any] = json.loads(raw.strip())
        except json.JSONDecodeError:
            return error_response(IPCError.MALFORMED_REQUEST, "JSON parse error")

        # Strip injected trust claims unconditionally
        for banned in ("is_admin", "role", "admin_session_id"):
            request.pop(banned, None)

        cmd_str = request.get("cmd", "")
        try:
            cmd = IPCCommand(cmd_str)
        except ValueError:
            logger.warning("IPC: unknown command %r", cmd_str)
            return error_response(IPCError.INVALID_COMMAND, f"unknown command: {cmd_str!r}")

        handler = self._handlers.get(cmd)
        if handler is None:
            return error_response(IPCError.INVALID_COMMAND, f"no handler for {cmd}")

        logger.debug("IPC received command=%s (conn_id=%s)", cmd, conn_id)
        try:
            data = handler(request)
            logger.debug("IPC command=%s dispatched successfully (conn_id=%s)", cmd, conn_id)
            if isinstance(data, dict) and data.get("ok") is False:
                return data
            return ok_response(data)
        except Exception as exc:
            logger.exception("IPC handler error for %s", cmd)
            return error_response(IPCError.INTERNAL_ERROR, str(exc))



# ---------------------------------------------------------------------------
# DACL builder (Windows only)
# ---------------------------------------------------------------------------

def _build_pipe_dacl() -> Any:
    """Return a SECURITY_DESCRIPTOR allowing LocalSystem + local users,
    denying NETWORK SID so the pipe is only reachable locally."""
    if not _HAS_WIN32:
        return None
    sd = win32security.SECURITY_DESCRIPTOR()
    dacl = win32security.ACL()
    # BUILTIN\Users — interactive sessions
    users_sid = win32security.CreateWellKnownSid(win32security.WinBuiltinUsersSid, None)
    dacl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, users_sid)
    # NT AUTHORITY\SYSTEM — service account
    system_sid = win32security.CreateWellKnownSid(win32security.WinLocalSystemSid, None)
    dacl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, system_sid)
    # NETWORK — deny remote access
    network_sid = win32security.CreateWellKnownSid(win32security.WinNetworkSid, None)
    dacl.AddAccessDeniedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, network_sid)
    sd.SetSecurityDescriptorDacl(1, dacl, 0)
    return sd


# ---------------------------------------------------------------------------
# Socket port helpers (fallback transport)
# ---------------------------------------------------------------------------

def _write_socket_port(port: int) -> None:
    try:
        with open(SOCKET_PORT_FILE, "w", encoding="utf-8") as f:
            f.write(str(port))
    except OSError:
        pass


def _read_socket_port() -> int | None:
    try:
        with open(SOCKET_PORT_FILE, encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def _clear_socket_port() -> None:
    try:
        os.unlink(SOCKET_PORT_FILE)
    except OSError:
        pass
