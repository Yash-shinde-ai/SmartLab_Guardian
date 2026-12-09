from datetime import datetime, timezone
import hashlib
import hmac
import logging
import os
import secrets
from typing import Annotated
import uuid

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..core.agent_auth import MIN_TOKEN_LENGTH, configured_tokens, has_device_credential
from ..core.database import commit_with_rollback, get_db
from ..models.models import (
    AdminAccount,
    AdminSession,
    AuthorizationAuditEvent,
    Device,
    Lab,
    WorkstationEnrollment,
)
from .auth import AuthService

device_auth_logger = logging.getLogger("backend.device_auth")
_auth_service = AuthService()
ENROLLMENT_KEY_ENV = "SMARTLAB_DEVICE_ENROLLMENT_KEY"
RESERVED_DASHBOARD_IDENTITY = "WEB_DASHBOARD"


def _hash_device_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_device_token() -> tuple[str, str]:
    """Generate a high-entropy raw device bearer token and its SHA-256 hex digest."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, _hash_device_token(raw_token)


def validate_device_identity_allowed(device_id: str) -> None:
    """Reject reserved non-physical identities such as WEB_DASHBOARD."""
    if device_id.strip().upper() == RESERVED_DASHBOARD_IDENTITY:
        raise HTTPException(
            status_code=400,
            detail="WEB_DASHBOARD is reserved and cannot be enrolled as a workstation device",
        )


def verify_enrollment_key(provided_key: str | None) -> bool:
    """Validate X-Enrollment-Key using constant-time digest comparison; fail closed when unset."""
    configured_key = os.getenv(ENROLLMENT_KEY_ENV, "").strip()
    if not configured_key or not provided_key:
        return False
    supplied = provided_key.strip()
    if not supplied:
        return False
    expected_digest = hashlib.sha256(configured_key.encode("utf-8")).digest()
    supplied_digest = hashlib.sha256(supplied.encode("utf-8")).digest()
    return hmac.compare_digest(expected_digest, supplied_digest)


def resolve_optional_admin_session(authorization: str | None, db: Session) -> AdminSession | None:
    """Validate Bearer AdminSession if Authorization header is supplied; raise 401 if malformed/invalid."""
    if authorization is None:
        return None
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    session = _auth_service.get_session(db, token)
    if session is None or _auth_service.validate_session_account(db, session) is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return session


def record_device_auth_audit(
    db: Session,
    admin_id: str | None,
    resource_type: str,
    resource_id: str,
    lab_id: str | None,
    result: str,
) -> None:
    """Persist an AuthorizationAuditEvent when an admin action targets an existing lab."""
    if not admin_id or not lab_id:
        return
    resolved_lab = db.get(Lab, lab_id) or db.query(Lab).filter_by(name=lab_id).first()
    if resolved_lab is None:
        return
    try:
        db.add(
            AuthorizationAuditEvent(
                event_id=str(uuid.uuid4()),
                admin_id=admin_id,
                resource_type=resource_type,
                resource_id=resource_id,
                resource_lab_id=resolved_lab.lab_id,
                result=result,
            )
        )
    except Exception as exc:
        device_auth_logger.warning("Failed to queue device auth audit event: %s", exc.__class__.__name__)


def assign_device_credential_hash(
    device: Device,
    token_hash: str,
    now_utc: datetime | None = None,
) -> datetime:
    """Synchronize both legacy and current device credential columns onto a Device row."""
    resolved_now = now_utc or datetime.now(timezone.utc)
    device.device_token_hash = token_hash
    device.device_token_created_at = resolved_now
    device.credential_hash = token_hash
    device.enrolled_at = device.enrolled_at or resolved_now
    return resolved_now


def clear_device_credential(device: Device) -> None:
    """Clear both device credential hash columns atomically."""
    device.device_token_hash = None
    device.device_token_created_at = None
    device.credential_hash = None


def issue_token_for_device(device: Device) -> tuple[str, datetime]:
    """Mint and assign a fresh hashed device credential onto a Device row."""
    raw_token, token_hash = generate_device_token()
    now_utc = assign_device_credential_hash(device, token_hash)
    return raw_token, now_utc


def update_enrollment_for_token(
    db: Session,
    device: Device,
    status: str,
    *,
    consumed_at: datetime | None = None,
) -> None:
    enrollment = db.get(WorkstationEnrollment, device.device_id)
    if enrollment is None:
        return
    enrollment.status = status
    enrollment.enrollment_code_hash = None
    enrollment.expires_at = None
    if status == "ACTIVE":
        enrollment.consumed_at = consumed_at or datetime.now(timezone.utc)


def _update_enrollment_for_token(db: Session, device: Device, status: str) -> None:
    update_enrollment_for_token(db, device, status)


def provision_device_token(
    db: Session,
    device: Device,
    admin_session: AdminSession,
) -> tuple[str, datetime]:
    """Provision an initial token for an unclaimed device (no active credential hashes)."""
    validate_device_identity_allowed(device.device_id)
    if has_device_credential(device):
        raise HTTPException(
            status_code=409,
            detail="Device already has an active token; use token rotation instead",
        )
    raw_token, created_at = issue_token_for_device(device)
    update_enrollment_for_token(db, device, "ACTIVE", consumed_at=created_at)
    token_hash = device.device_token_hash or ""
    record_device_auth_audit(
        db,
        admin_session.admin_id,
        "DEVICE_TOKEN_PROVISION",
        device.device_id,
        device.lab_id or device.lab_name,
        "ALLOWED",
    )
    commit_with_rollback(db)
    db.refresh(device)
    device_auth_logger.info(
        "Device token provisioned with prefix %s",
        token_hash[:8],
        extra={
            "device_id": device.device_id,
            "admin_id": admin_session.admin_id,
            "token_hash_prefix": token_hash[:8],
        },
    )
    return raw_token, created_at


def rotate_device_token(
    db: Session,
    device: Device,
    admin_session: AdminSession,
) -> tuple[str, datetime]:
    """Rotate an enrolled device's credential, immediately invalidating the previous token."""
    validate_device_identity_allowed(device.device_id)
    if not has_device_credential(device):
        raise HTTPException(
            status_code=409,
            detail="Device has no active token to rotate; provision a token first",
        )
    raw_token, created_at = issue_token_for_device(device)
    update_enrollment_for_token(db, device, "ACTIVE", consumed_at=created_at)
    token_hash = device.device_token_hash or ""
    record_device_auth_audit(
        db,
        admin_session.admin_id,
        "DEVICE_TOKEN_ROTATE",
        device.device_id,
        device.lab_id or device.lab_name,
        "ALLOWED",
    )
    commit_with_rollback(db)
    db.refresh(device)
    device_auth_logger.info(
        "Device token rotated with new prefix %s",
        token_hash[:8],
        extra={
            "device_id": device.device_id,
            "admin_id": admin_session.admin_id,
            "token_hash_prefix": token_hash[:8],
        },
    )
    return raw_token, created_at


def revoke_device_token(
    db: Session,
    device: Device,
    admin_session: AdminSession,
) -> bool:
    """Revoke a device's credential across both credential columns."""
    validate_device_identity_allowed(device.device_id)
    was_enrolled = has_device_credential(device)
    clear_device_credential(device)
    update_enrollment_for_token(db, device, "REVOKED")
    record_device_auth_audit(
        db,
        admin_session.admin_id,
        "DEVICE_TOKEN_REVOKE",
        device.device_id,
        device.lab_id or device.lab_name,
        "ALLOWED",
    )
    commit_with_rollback(db)
    db.refresh(device)
    device_auth_logger.info(
        "Device token revoked",
        extra={
            "device_id": device.device_id,
            "admin_id": admin_session.admin_id,
            "was_enrolled": was_enrolled,
        },
    )
    return was_enrolled


def _lookup_device_by_presented_token(presented_token: str, db: Session) -> Device | None:
    token_hash = _hash_device_token(presented_token)
    device = db.query(Device).filter_by(device_token_hash=token_hash).first()
    if device is not None and device.device_token_hash is not None and hmac.compare_digest(device.device_token_hash, token_hash):
        return device
    device = db.query(Device).filter_by(credential_hash=token_hash).first()
    if device is not None and device.credential_hash is not None and hmac.compare_digest(device.credential_hash, token_hash):
        return device
    try:
        configured = configured_tokens()
    except HTTPException:
        configured = {}
    for candidate_id, expected_token in configured.items():
        if len(expected_token) >= MIN_TOKEN_LENGTH and hmac.compare_digest(
            expected_token.encode("utf-8"), presented_token.encode("utf-8")
        ):
            candidate = db.get(Device, candidate_id)
            if candidate is not None and not has_device_credential(candidate):
                return candidate
    return None


def require_device(
    x_device_token: Annotated[str | None, Header(alias="X-Device-Token")] = None,
    x_smartlab_agent_token: Annotated[str | None, Header(alias="X-SmartLab-Agent-Token")] = None,
    db: Session = Depends(get_db),
) -> Device:
    """Authenticate a PC Agent using either X-Device-Token or X-SmartLab-Agent-Token."""
    presented = (x_device_token or x_smartlab_agent_token or "").strip()
    if not presented:
        raise HTTPException(status_code=401, detail="Device authentication required")

    token_hash = _hash_device_token(presented)
    device = _lookup_device_by_presented_token(presented, db)
    if device is None:
        raise HTTPException(status_code=401, detail="Invalid device token")
    if device.decommissioned_at is not None:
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
    presented = (raw_token or "").strip()
    if not presented:
        raise HTTPException(status_code=401, detail="Device authentication required")
    device = _lookup_device_by_presented_token(presented, db)
    if device is None or device.decommissioned_at is not None:
        raise HTTPException(status_code=401, detail="Invalid device token")
    if device.device_id != expected_device_id:
        raise HTTPException(status_code=403, detail="Device token does not match device")
    return device
