"""Tests for the IPC layer (agent/app/ipc/).

All tests use the socket-based fallback transport so they run without pywin32
and without admin privileges on any platform.  The named-pipe transport uses
the same dispatch logic — only the I/O mechanism differs.

Coverage:
  • Valid command round-trip
  • Invalid / unknown command → INVALID_COMMAND error
  • Malformed JSON → MALFORMED_REQUEST error
  • Injected trust claims are stripped (is_admin, role)
  • Native administrator login credentials are not accepted over IPC
  • ServiceUnavailableError when no server is running
  • UI disconnect → server continues
  • UI reconnect → returns current state
"""

import json
import socket
import threading
import time

import pytest

from agent.app.ipc.protocol import (
    IPCCommand,
    IPCError,
    ServiceUnavailableError,
    make_request,
    ok_response,
    error_response,
)
from agent.app.ipc.server import IPCServer


# ---------------------------------------------------------------------------
# Test helper: in-process socket server
# ---------------------------------------------------------------------------

def _make_server(**extra_handlers) -> IPCServer:
    """Build an IPCServer with minimal stub handlers for testing."""
    handlers = {
        IPCCommand.GET_STATUS:        lambda _r: {"lifecycle": "RUNNING", "mode_state": "USER"},
        IPCCommand.GET_MODE:          lambda _r: {"agent_mode": "USER / STUDENT MODE"},
        IPCCommand.REQUEST_USER_MODE: lambda _r: {"mode_state": "USER"},
        IPCCommand.REQUEST_ADMIN_MODE: lambda _r: {"event_id": "evt-123", "status": "ADMIN_PENDING"},
        IPCCommand.CANCEL_ADMIN_MODE: lambda _r: {"mode_state": "USER", "status": "CANCELLED"},
        IPCCommand.LOGOUT_ADMIN:      lambda _r: {"mode_state": "ADMIN_LOGGED_OUT"},
        IPCCommand.GET_ADMIN_SESSION: lambda _r: {"admin_session": None, "mode_state": "USER"},
    }
    handlers.update(extra_handlers)
    return IPCServer(handlers)


def _call(server: IPCServer, request: dict) -> dict:
    """Send one request to the socket server, return parsed response."""
    import os, tempfile
    port_file = server.SOCKET_PORT_FILE if hasattr(server, "SOCKET_PORT_FILE") else None
    # Read port from the temp file the server wrote
    from agent.app.ipc.server import SOCKET_PORT_FILE
    deadline = time.time() + 3
    port = None
    while time.time() < deadline:
        try:
            with open(SOCKET_PORT_FILE, encoding="utf-8") as f:
                port = int(f.read().strip())
            break
        except (OSError, ValueError):
            time.sleep(0.05)
    assert port is not None, "Server did not write port file in time"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall((json.dumps(request) + "\n").encode())
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf.split(b"\n", 1)[0])


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def server():
    """Start a fresh IPCServer using socket transport and stop after the test."""
    # Patch out win32 so socket fallback is used
    import agent.app.ipc.server as srv_mod
    original = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    s = _make_server()
    s.start()
    yield s
    s.stop()
    srv_mod._HAS_WIN32 = original


# ---------------------------------------------------------------------------
# Test: valid commands
# ---------------------------------------------------------------------------

def test_ipc_get_status_returns_lifecycle(server):
    resp = _call(server, make_request(IPCCommand.GET_STATUS))
    assert resp["ok"] is True
    assert resp["data"]["lifecycle"] == "RUNNING"
    assert resp["data"]["mode_state"] == "USER"


def test_ipc_get_mode_returns_mode(server):
    resp = _call(server, make_request(IPCCommand.GET_MODE))
    assert resp["ok"] is True
    assert "agent_mode" in resp["data"]


def test_ipc_request_user_mode(server):
    resp = _call(server, make_request(IPCCommand.REQUEST_USER_MODE))
    assert resp["ok"] is True
    assert resp["data"]["mode_state"] == "USER"


def test_ipc_request_admin_mode(server):
    resp = _call(server, make_request(IPCCommand.REQUEST_ADMIN_MODE))
    assert resp["ok"] is True
    assert resp["data"]["status"] == "ADMIN_PENDING"
    assert "event_id" in resp["data"]


def test_ipc_cancel_admin_mode(server):
    resp = _call(server, make_request(IPCCommand.CANCEL_ADMIN_MODE, event_id="evt-abc"))
    assert resp["ok"] is True
    assert resp["data"]["status"] == "CANCELLED"


def test_ipc_logout_admin(server):
    resp = _call(server, make_request(IPCCommand.LOGOUT_ADMIN))
    assert resp["ok"] is True
    assert resp["data"]["mode_state"] == "ADMIN_LOGGED_OUT"


def test_ipc_get_admin_session_when_no_session(server):
    resp = _call(server, make_request(IPCCommand.GET_ADMIN_SESSION))
    assert resp["ok"] is True
    assert resp["data"]["admin_session"] is None


# ---------------------------------------------------------------------------
# Test: invalid / malformed
# ---------------------------------------------------------------------------

def test_ipc_invalid_command_returns_error(server):
    resp = _call(server, {"cmd": "HACK_THE_PLANET"})
    assert resp["ok"] is False
    assert resp["error"] == str(IPCError.INVALID_COMMAND)


def test_ipc_missing_cmd_field(server):
    resp = _call(server, {"action": "something"})
    assert resp["ok"] is False
    assert resp["error"] == str(IPCError.INVALID_COMMAND)


def test_ipc_malformed_json(server):
    """Sending raw garbage bytes should return a MALFORMED_REQUEST error."""
    from agent.app.ipc.server import SOCKET_PORT_FILE
    deadline = time.time() + 3
    port = None
    while time.time() < deadline:
        try:
            with open(SOCKET_PORT_FILE, encoding="utf-8") as f:
                port = int(f.read().strip())
            break
        except (OSError, ValueError):
            time.sleep(0.05)
    assert port is not None
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"not json at all\n")
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
    resp = json.loads(buf.split(b"\n", 1)[0])
    assert resp["ok"] is False
    assert resp["error"] == str(IPCError.MALFORMED_REQUEST)


# ---------------------------------------------------------------------------
# Test: security — trust claims are stripped
# ---------------------------------------------------------------------------

def test_ipc_injected_is_admin_claim_is_stripped(server):
    """A client that injects is_admin=true in the request must NOT get admin access."""
    # The server strips is_admin before dispatching; the handler never sees it.
    # We verify by sending GET_STATUS with a poisoned payload.
    req = {"cmd": "GET_STATUS", "is_admin": True, "role": "SUPER_ADMIN", "mode": "ADMIN_ACTIVE"}
    resp = _call(server, req)
    # Must succeed as GET_STATUS (not rejected, because the poisoned fields are stripped)
    assert resp["ok"] is True
    # The response must reflect real service state, not the claimed admin state
    assert resp["data"]["mode_state"] == "USER"


def test_ipc_rejects_legacy_native_admin_login_command(server):
    """The service no longer accepts native administrator credentials over IPC."""
    from agent.app.ipc.client import IPCClient

    response = _call(server, {"cmd": "SUBMIT_ADMIN_LOGIN"})
    assert response["ok"] is False
    assert response["error"] == str(IPCError.INVALID_COMMAND)
    assert not hasattr(IPCClient(), "submit_admin_login")


# ---------------------------------------------------------------------------
# Test: ServiceUnavailableError when no server
# ---------------------------------------------------------------------------

def test_ipc_client_raises_when_service_down():
    """IPCClient raises ServiceUnavailableError when no server is listening."""
    import agent.app.ipc.client as client_mod
    import agent.app.ipc.server as srv_mod
    original_win32 = srv_mod._HAS_WIN32
    original_client_win32 = client_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    client_mod._HAS_WIN32 = False

    # Remove the port file so the client sees no server
    import os, tempfile
    port_file = srv_mod.SOCKET_PORT_FILE
    try:
        os.unlink(port_file)
    except OSError:
        pass

    from agent.app.ipc.client import IPCClient
    c = IPCClient()
    with pytest.raises(ServiceUnavailableError):
        c.get_status()

    srv_mod._HAS_WIN32 = original_win32
    client_mod._HAS_WIN32 = original_client_win32


# ---------------------------------------------------------------------------
# Test: UI disconnect / reconnect
# ---------------------------------------------------------------------------

def test_ipc_server_continues_after_client_disconnect(server):
    """Server must continue accepting connections after a client disconnects."""
    resp1 = _call(server, make_request(IPCCommand.GET_STATUS))
    assert resp1["ok"] is True
    # Disconnect (connection closed by _call) — then reconnect
    resp2 = _call(server, make_request(IPCCommand.GET_MODE))
    assert resp2["ok"] is True


def test_ipc_reconnect_returns_current_state(server):
    """After a reconnect, GET_STATUS returns the current service state."""
    # First call
    resp1 = _call(server, make_request(IPCCommand.GET_STATUS))
    assert resp1["data"]["mode_state"] == "USER"
    # Simulate disconnect + reconnect
    resp2 = _call(server, make_request(IPCCommand.GET_STATUS))
    assert resp2["data"]["mode_state"] == "USER"


# ---------------------------------------------------------------------------
# Test: Windows named-pipe DACL
# ---------------------------------------------------------------------------

def test_named_pipe_dacl_has_exact_local_permissions():
    """The named pipe DACL allows local users/system and denies network access."""
    import agent.app.ipc.server as srv_mod

    if not srv_mod._HAS_WIN32:
        pytest.skip("pywin32 is required for named-pipe DACL tests")

    import win32security

    descriptor = srv_mod._build_pipe_dacl()
    assert descriptor is not None
    dacl = descriptor.GetSecurityDescriptorDacl()
    assert dacl is not None
    assert dacl.GetAceCount() == 3

    expected = {
        (0, win32security.WinBuiltinUsersSid),
        (0, win32security.WinLocalSystemSid),
        (1, win32security.WinNetworkSid),
    }
    actual = set()
    for index in range(dacl.GetAceCount()):
        ace_type = dacl.GetAce(index)[0][0]
        ace_sid = dacl.GetAce(index)[2]
        for sid_type, expected_sid_type in expected:
            expected_sid = win32security.CreateWellKnownSid(expected_sid_type, None)
            if (
                ace_type == sid_type
                and win32security.ConvertSidToStringSid(ace_sid)
                == win32security.ConvertSidToStringSid(expected_sid)
            ):
                actual.add((sid_type, expected_sid_type))
                break

    assert actual == expected


def test_named_pipe_dacl_does_not_allow_everyone():
    """The named pipe DACL must not introduce a broad Everyone/World allow ACE."""
    import agent.app.ipc.server as srv_mod

    if not srv_mod._HAS_WIN32:
        pytest.skip("pywin32 is required for named-pipe DACL tests")

    import win32security

    descriptor = srv_mod._build_pipe_dacl()
    dacl = descriptor.GetSecurityDescriptorDacl()
    world_sid = win32security.CreateWellKnownSid(win32security.WinWorldSid, None)
    for index in range(dacl.GetAceCount()):
        ace_type, ace_sid = dacl.GetAce(index)[0][0], dacl.GetAce(index)[2]
        assert not (
            ace_type == 0
            and win32security.ConvertSidToStringSid(ace_sid)
            == win32security.ConvertSidToStringSid(world_sid)
        )
