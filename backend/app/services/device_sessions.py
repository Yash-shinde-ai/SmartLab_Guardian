"""Validation and lifecycle helpers for DeviceSession foreign key references."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models.models import DeviceSession

logger = logging.getLogger("backend.device_sessions")


def resolve_device_session_id(
    db: Session,
    device_id: str,
    session_id: str | None,
    *,
    allow_inactive: bool = False,
) -> str | None:
    """Validate and resolve a nullable device_session_id against device_sessions.

    - None -> returns None.
    - Malformed (non-UUID) -> raises HTTP 422 so invalid references are never persisted.
    - Cross-device (session belongs to another device_id) -> raises HTTP 400.
    - Missing (valid UUID not present in device_sessions) -> logs a warning and returns None
      to preserve foreign-key integrity on nullable session references.
    - Inactive/expired (status != 'active' when allow_inactive=False) -> logs a warning
      and returns None.
    """
    if session_id is None:
        return None

    try:
        normalized = str(UUID(session_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail="Invalid device_session_id format") from exc

    device_session = db.get(DeviceSession, normalized)
    if device_session is None:
        logger.warning(
            "Missing device_session_id %s for device %s; storing null session reference",
            normalized,
            device_id,
        )
        return None

    if device_session.device_id != device_id:
        raise HTTPException(
            status_code=400,
            detail="device_session_id does not belong to the specified device",
        )

    if not allow_inactive and device_session.status != "active":
        logger.warning(
            "Inactive/expired device_session_id %s (status=%s) for device %s; storing null session reference",
            normalized,
            device_session.status,
            device_id,
        )
        return None

    return device_session.session_id
