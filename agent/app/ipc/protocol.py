"""IPC protocol definitions for SmartLab Guardian service ↔ UI communication.

All commands that cross the pipe boundary are enumerated here.  The server
validates every incoming command against this whitelist; arbitrary Python
execution and shell commands are NOT supported.

Wire format: newline-delimited JSON.
  Request:  {"cmd": "<COMMAND>", ...optional fields...}
  Response: {"ok": true, "data": {...}}
            {"ok": false, "error": "<ERROR_CODE>"}
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


# ---------------------------------------------------------------------------
# Command names
# ---------------------------------------------------------------------------

class IPCCommand(StrEnum):
    """Explicit whitelist of commands the UI may send to the service."""
    GET_STATUS          = "GET_STATUS"
    GET_MODE            = "GET_MODE"
    REQUEST_USER_MODE   = "REQUEST_USER_MODE"
    REQUEST_ADMIN_MODE  = "REQUEST_ADMIN_MODE"
    CANCEL_ADMIN_MODE   = "CANCEL_ADMIN_MODE"
    SUBMIT_WORKSTATION_ENROLLMENT_CODE = "SUBMIT_WORKSTATION_ENROLLMENT_CODE"
    LOGOUT_ADMIN        = "LOGOUT_ADMIN"
    GET_ADMIN_SESSION   = "GET_ADMIN_SESSION"
    GET_SHUTDOWN_WARNING = "GET_SHUTDOWN_WARNING"
    ACK_SHUTDOWN_WARNING = "ACK_SHUTDOWN_WARNING"
    CANCEL_SHUTDOWN = "CANCEL_SHUTDOWN"
    # Student features (no privileges: they only ask for help, read notices and report camera signals)
    RAISE_HAND = "RAISE_HAND"
    CANCEL_HAND = "CANCEL_HAND"
    GET_HAND_STATUS = "GET_HAND_STATUS"
    GET_NOTIFICATIONS = "GET_NOTIFICATIONS"
    COMMAND_DONE = "COMMAND_DONE"
    GET_VISION_CONFIG = "GET_VISION_CONFIG"
    VISION_REPORT = "VISION_REPORT"


# Commands that carry credentials or change privileged state.
# The server applies extra validation for these.
PRIVILEGED_COMMANDS: frozenset[IPCCommand] = frozenset({
    IPCCommand.LOGOUT_ADMIN,
    IPCCommand.REQUEST_ADMIN_MODE,
    IPCCommand.CANCEL_ADMIN_MODE,
    IPCCommand.SUBMIT_WORKSTATION_ENROLLMENT_CODE,
})


# ---------------------------------------------------------------------------
# Error codes
# ---------------------------------------------------------------------------

class IPCError(StrEnum):
    INVALID_COMMAND     = "INVALID_COMMAND"
    MALFORMED_REQUEST   = "MALFORMED_REQUEST"
    NO_PENDING_ATTEMPT  = "NO_PENDING_ATTEMPT"
    AUTH_FAILED         = "AUTH_FAILED"
    NOT_AUTHORIZED      = "NOT_AUTHORIZED"
    SERVICE_BUSY        = "SERVICE_BUSY"
    RATE_LIMITED        = "RATE_LIMITED"
    INTERNAL_ERROR      = "INTERNAL_ERROR"


# ---------------------------------------------------------------------------
# Message builders
# ---------------------------------------------------------------------------

def make_request(cmd: IPCCommand, **kwargs: Any) -> dict[str, Any]:
    """Build a request dict.  Caller must NOT include role/is_admin claims."""
    payload: dict[str, Any] = {"cmd": str(cmd)}
    payload.update(kwargs)
    # Reject any attempt to inject trust claims
    for banned in ("is_admin", "role", "mode", "admin_session_id"):
        payload.pop(banned, None)
    return payload


def ok_response(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "data": data}


def error_response(code: IPCError, detail: str = "") -> dict[str, Any]:
    return {"ok": False, "error": str(code), "detail": detail}


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ServiceUnavailableError(OSError):
    """Raised by the IPC client when the service pipe/socket is not present."""
