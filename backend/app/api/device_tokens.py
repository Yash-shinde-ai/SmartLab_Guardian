from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.agent_auth import has_device_credential
from ..core.database import get_db
from ..models.models import AdminSession, Device, Lab
from ..schemas.schemas import DeviceTokenActionResponse, DeviceTokenStatusResponse
from ..services.device_auth import (
    authenticate_device_token,
    provision_device_token,
    resolve_optional_admin_session,
    revoke_device_token,
    rotate_device_token,
    validate_device_identity_allowed,
    verify_enrollment_key,
)
from ..services.workstation_enrollment import broadcast_workstation_enrollment_update
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1/devices", tags=["device-tokens"])


def _require_admin_scope_for_device(
    db: Session,
    session: AdminSession,
    device: Device,
    resource_type: str,
) -> None:
    if session.role == "SUPER_ADMIN":
        return
    lab_ref = device.lab_id or device.lab_name
    if not lab_ref:
        raise HTTPException(status_code=403, detail="Laboratory access denied")
    require_lab_access(
        session,
        lab_ref,
        db,
        resource_type=resource_type,
        resource_id=device.device_id,
    )


def _authorized_device_for_admin(
    db: Session,
    device_id: str,
    session: AdminSession,
    resource_type: str,
) -> Device:
    validate_device_identity_allowed(device_id)
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    if device.decommissioned_at is not None:
        raise HTTPException(status_code=404, detail="Device not found")
    _require_admin_scope_for_device(db, session, device, resource_type)
    return device


def authorize_device_registration(
    db: Session,
    device: Device | None,
    device_id: str,
    existing_lab: Lab | None,
    *,
    x_device_token: str | None,
    x_enrollment_key: str | None,
    authorization: str | None,
) -> AdminSession | None:
    """Enforce enrollment authorization and protect already-enrolled devices from takeover."""
    admin_session = resolve_optional_admin_session(authorization, db) if authorization is not None else None

    if has_device_credential(device):
        if x_device_token:
            authenticate_device_token(x_device_token, db, device_id)
            if device.lab_id is not None and (existing_lab is None or existing_lab.lab_id != device.lab_id):
                raise HTTPException(status_code=403, detail="Device cannot reassign laboratory")
            return None
        if admin_session is not None:
            if admin_session.role not in {"SUPER_ADMIN", "LAB_ADMIN"}:
                raise HTTPException(status_code=403, detail="Insufficient role")
            _require_admin_scope_for_device(db, admin_session, device, "DEVICE_ENROLLMENT")
            raise HTTPException(
                status_code=409,
                detail="Device is already enrolled; authenticate with X-Device-Token or use admin token rotation",
            )
        if verify_enrollment_key(x_enrollment_key):
            raise HTTPException(
                status_code=409,
                detail="Device is already enrolled; authenticate with X-Device-Token or use admin token rotation",
            )
        raise HTTPException(status_code=401, detail="Device authentication required")

    if admin_session is not None:
        if admin_session.role not in {"SUPER_ADMIN", "LAB_ADMIN"}:
            raise HTTPException(status_code=403, detail="Insufficient role")
        if admin_session.role != "SUPER_ADMIN":
            if existing_lab is None:
                raise HTTPException(status_code=403, detail="Laboratory access denied")
            require_lab_access(
                admin_session,
                existing_lab.lab_id,
                db,
                resource_type="DEVICE_ENROLLMENT",
                resource_id=device_id,
            )
            if device is not None:
                _require_admin_scope_for_device(db, admin_session, device, "DEVICE_ENROLLMENT")
        return admin_session

    if verify_enrollment_key(x_enrollment_key):
        return None

    detail = (
        "Invalid or revoked device token; enrollment authorization required"
        if x_device_token
        else "Enrollment authorization required"
    )
    raise HTTPException(status_code=401, detail=detail)


@router.get("/{device_id}/token/status", response_model=DeviceTokenStatusResponse)
def get_device_token_status(
    device_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> DeviceTokenStatusResponse:
    device = _authorized_device_for_admin(db, device_id, session, "DEVICE_TOKEN_STATUS")
    return DeviceTokenStatusResponse(
        device_id=device.device_id,
        enrolled=has_device_credential(device),
        device_token_created_at=device.device_token_created_at or device.enrolled_at,
    )


@router.post("/{device_id}/token/provision", response_model=DeviceTokenActionResponse)
async def provision_token_endpoint(
    device_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> DeviceTokenActionResponse:
    device = _authorized_device_for_admin(db, device_id, session, "DEVICE_TOKEN_PROVISION")
    raw_token, created_at = provision_device_token(db, device, session)
    await broadcast_workstation_enrollment_update(db, device.device_id)
    return DeviceTokenActionResponse(
        device_id=device.device_id,
        status="PROVISIONED",
        enrolled=True,
        device_token=raw_token,
        device_token_created_at=created_at,
    )


@router.post("/{device_id}/token/rotate", response_model=DeviceTokenActionResponse)
async def rotate_token_endpoint(
    device_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> DeviceTokenActionResponse:
    device = _authorized_device_for_admin(db, device_id, session, "DEVICE_TOKEN_ROTATE")
    raw_token, created_at = rotate_device_token(db, device, session)
    await broadcast_workstation_enrollment_update(db, device.device_id)
    return DeviceTokenActionResponse(
        device_id=device.device_id,
        status="ROTATED",
        enrolled=True,
        device_token=raw_token,
        device_token_created_at=created_at,
    )


@router.post("/{device_id}/token/revoke", response_model=DeviceTokenActionResponse)
async def revoke_token_endpoint(
    device_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> DeviceTokenActionResponse:
    device = _authorized_device_for_admin(db, device_id, session, "DEVICE_TOKEN_REVOKE")
    was_enrolled = revoke_device_token(db, device, session)
    await broadcast_workstation_enrollment_update(db, device.device_id)
    return DeviceTokenActionResponse(
        device_id=device.device_id,
        status="REVOKED" if was_enrolled else "ALREADY_REVOKED",
        enrolled=False,
        device_token=None,
        device_token_created_at=None,
    )
