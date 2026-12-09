"""Workstation enrollment for multi-PC labs.

An administrator enrolls a PC from the dashboard: the server creates the device record and a one-time credential.
Only its SHA-256 hash is stored, so the plaintext is shown exactly once and goes into the PC's agent config (the
installer script writes it to a file only SYSTEM and Administrators can read). Rotating replaces the credential;
decommissioning permanently refuses the PC.
"""

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.agent_auth import RESERVED_DEVICE_IDS, has_device_credential, hash_token, new_token
from ..models.models import AdminSession, Device, Lab
from ..services.device_auth import (
    assign_device_credential_hash,
    clear_device_credential,
    record_device_auth_audit,
    update_enrollment_for_token,
)
from .admin_overview import ONLINE_FOR, assigned_labs, utc
from .auth import get_db, require_lab_access, require_roles

router = APIRouter(prefix="/api/v1/admin/devices")
require_lab_admin = require_roles("SUPER_ADMIN", "LAB_ADMIN")
DEVICE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class Enrollment(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    pc_number: str = Field(min_length=1, max_length=100)
    device_name: str = Field(min_length=1, max_length=255)
    lab_id: str = Field(min_length=1, max_length=100)

    @field_validator("device_id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        value = value.strip()
        if not DEVICE_ID.match(value) or value in RESERVED_DEVICE_IDS:
            raise ValueError("Use letters, digits, dot, dash or underscore, e.g. LAB1-PC07.")
        return value


def device_row(device: Device, now: datetime) -> dict:
    seen = utc(device.last_seen_at)
    return {
        "device_id": device.device_id, "pc_number": device.pc_number, "device_name": device.device_name,
        "lab_id": device.lab_id, "lab_name": device.lab_name, "enrolled": has_device_credential(device),
        "enrolled_at": utc(device.enrolled_at or device.device_token_created_at), "decommissioned_at": utc(device.decommissioned_at),
        "agent_version": device.agent_version, "last_seen_at": seen,
        "online": seen is not None and now - ONLINE_FOR <= seen <= now,
    }


def issued(device: Device, token: str) -> dict:
    return {
        "device": device_row(device, datetime.now(timezone.utc)),
        "token": token,
        "agent_config": {
            "SMARTLAB_DEVICE_ID": device.device_id, "SMARTLAB_PC_NUMBER": device.pc_number,
            "SMARTLAB_DEVICE_NAME": device.device_name, "SMARTLAB_LAB_NAME": device.lab_name,
            "SMARTLAB_AGENT_TOKEN": token,
        },
        "notice": "Copy this credential now. It is stored only as a hash and cannot be shown again.",
    }


@router.get("")
def list_devices(db: Session = Depends(get_db), session: AdminSession = Depends(require_lab_admin)) -> list[dict]:
    query = select(Device).where(Device.device_id.not_in(RESERVED_DEVICE_IDS)).order_by(Device.lab_name, Device.pc_number)
    if session.role != "SUPER_ADMIN":
        query = query.where(Device.lab_id.in_(assigned_labs(session)))
    now = datetime.now(timezone.utc)
    return [device_row(device, now) for device in db.scalars(query)]


@router.post("/enroll", status_code=201)
def enroll(payload: Enrollment, db: Session = Depends(get_db), session: AdminSession = Depends(require_lab_admin)) -> dict:
    require_lab_access(session, payload.lab_id, db, "DEVICE", payload.device_id)
    lab = db.get(Lab, payload.lab_id)
    if lab is None or not lab.active:
        raise HTTPException(404, "Laboratory not found")
    device = db.get(Device, payload.device_id)
    if device is not None:
        if has_device_credential(device) or device.decommissioned_at:
            raise HTTPException(409, "This PC is already enrolled or decommissioned. Rotate its credential instead.")
        if device.lab_id and device.lab_id != lab.lab_id:
            require_lab_access(session, device.lab_id, db, "DEVICE", payload.device_id)
    clash = db.scalar(select(Device.device_id).where(
        Device.lab_id == lab.lab_id, func.lower(Device.pc_number) == payload.pc_number.strip().lower(),
        Device.device_id != payload.device_id, Device.decommissioned_at.is_(None),
    ))
    if clash:
        raise HTTPException(409, f"Seat {payload.pc_number} in this lab already belongs to {clash}.")
    if device is None:
        device = Device(device_id=payload.device_id)
        db.add(device)
    device.pc_number, device.device_name = payload.pc_number.strip(), payload.device_name.strip()
    device.lab_id, device.lab_name = lab.lab_id, lab.name
    token = new_token()
    now = datetime.now(timezone.utc)
    assign_device_credential_hash(device, hash_token(token), now)
    db.flush()
    update_enrollment_for_token(db, device, "ACTIVE", consumed_at=now)
    record_device_auth_audit(db, session.admin_id, "DEVICE_ENROLLMENT", device.device_id, lab.lab_id, "ALLOWED")
    db.commit()
    return issued(device, token)


def managed_device(db: Session, session: AdminSession, device_id: str) -> Device:
    device = db.get(Device, device_id)
    if device is None or device_id in RESERVED_DEVICE_IDS:
        raise HTTPException(404, "Device not found")
    if device.lab_id is None and session.role != "SUPER_ADMIN":
        raise HTTPException(403, "Laboratory access denied")
    if device.lab_id is not None:
        require_lab_access(session, device.lab_id, db, "DEVICE", device_id)
    return device


@router.post("/{device_id}/rotate-token")
def rotate(device_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_lab_admin)) -> dict:
    device = managed_device(db, session, device_id)
    if device.decommissioned_at is not None:
        raise HTTPException(409, "Decommissioned PCs cannot receive a new credential.")
    token = new_token()
    now = datetime.now(timezone.utc)
    assign_device_credential_hash(device, hash_token(token), now)
    update_enrollment_for_token(db, device, "ACTIVE", consumed_at=now)
    record_device_auth_audit(
        db,
        session.admin_id,
        "DEVICE_TOKEN_ROTATE",
        device.device_id,
        device.lab_id or device.lab_name,
        "ALLOWED",
    )
    db.commit()
    return issued(device, token)


@router.post("/{device_id}/decommission")
def decommission(device_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_lab_admin)) -> dict:
    device = managed_device(db, session, device_id)
    if device.decommissioned_at is None:
        had_credential = has_device_credential(device)
        device.decommissioned_at = datetime.now(timezone.utc)
        clear_device_credential(device)
        update_enrollment_for_token(db, device, "REVOKED")
        if had_credential:
            record_device_auth_audit(
                db,
                session.admin_id,
                "DEVICE_TOKEN_REVOKE",
                device.device_id,
                device.lab_id or device.lab_name,
                "ALLOWED",
            )
        record_device_auth_audit(
            db,
            session.admin_id,
            "WORKSTATION_DECOMMISSION",
            device.device_id,
            device.lab_id or device.lab_name,
            "ALLOWED",
        )
        db.commit()
    return device_row(device, datetime.now(timezone.utc))
