import hashlib
import logging
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..models.models import Device

device_auth_logger = logging.getLogger("backend.device_auth")


def _hash_device_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def require_device(
    x_device_token: Annotated[str | None, Header(alias="X-Device-Token")] = None,
    db: Session = Depends(get_db),
) -> Device:
    """Authenticate a PC Agent using only the supplied device token."""
    if not x_device_token:
        raise HTTPException(status_code=401, detail="Device authentication required")

    token_hash = _hash_device_token(x_device_token)
    device = db.query(Device).filter_by(device_token_hash=token_hash).first()
    if device is None:
        raise HTTPException(status_code=401, detail="Invalid device token")

    device_auth_logger.info(
        "Device authenticated with token hash prefix %s",
        token_hash[:8],
        extra={"device_id": device.device_id, "token_hash_prefix": token_hash[:8]},
    )
    return device


def require_device_for_id(device: Device, device_id: str) -> Device:
    """Return 403 rather than revealing another device's token or data."""
    if device.device_id != device_id:
        raise HTTPException(status_code=403, detail="Device token does not match device")
    return device


def authenticate_device_token(raw_token: str | None, db: Session, expected_device_id: str) -> Device:
    """Authenticate a raw token and enforce the requested device identity."""
    if not raw_token:
        raise HTTPException(status_code=401, detail="Device authentication required")
    token_hash = _hash_device_token(raw_token)
    device = db.query(Device).filter_by(device_token_hash=token_hash).first()
    if device is None:
        raise HTTPException(status_code=401, detail="Invalid device token")
    if device.device_id != expected_device_id:
        raise HTTPException(status_code=403, detail="Device token does not match device")
    return device
