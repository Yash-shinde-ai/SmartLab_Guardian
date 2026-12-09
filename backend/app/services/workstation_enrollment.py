from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import secrets
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.agent_auth import has_device_credential
from ..core.database import commit_with_rollback
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    AuthorizationAuditEvent,
    Device,
    Lab,
    WorkstationEnrollment,
)
from ..schemas.workstation_enrollment import WorkstationEnrollmentCreate, WorkstationUpdate
from ..api.auth import require_lab_access
from .device_auth import clear_device_credential, generate_device_token, validate_device_identity_allowed

logger = logging.getLogger("backend.workstation_enrollment")
ENROLLMENT_CODE_TTL = timedelta(minutes=10)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _record_admin_action(
    db: Session,
    session: AdminSession,
    device: Device,
    action: str,
) -> None:
    if device.lab_id is None:
        raise HTTPException(status_code=409, detail="Workstation has no canonical laboratory")
    db.add(
        AuthorizationAuditEvent(
            event_id=str(uuid.uuid4()),
            admin_id=session.admin_id,
            resource_type=action,
            resource_id=device.device_id,
            resource_lab_id=device.lab_id,
            result="ALLOWED",
        )
    )


def _authorize_lab(db: Session, session: AdminSession, lab: Lab) -> None:
    if session.role != "SUPER_ADMIN":
        require_lab_access(
            session,
            lab.lab_id,
            db,
            resource_type="WORKSTATION_ENROLLMENT",
            resource_id=lab.lab_id,
        )


def _authorize_device(db: Session, session: AdminSession, device: Device) -> None:
    if session.role == "SUPER_ADMIN":
        return
    if not device.lab_id:
        raise HTTPException(status_code=403, detail="Laboratory access denied")
    require_lab_access(
        session,
        device.lab_id,
        db,
        resource_type="WORKSTATION_ENROLLMENT",
        resource_id=device.device_id,
    )


def _latest_revocation(db: Session, device_id: str) -> AuthorizationAuditEvent | None:
    return db.execute(
        select(AuthorizationAuditEvent)
        .where(
            AuthorizationAuditEvent.resource_type == "DEVICE_TOKEN_REVOKE",
            AuthorizationAuditEvent.resource_id == device_id,
            AuthorizationAuditEvent.result == "ALLOWED",
        )
        .order_by(AuthorizationAuditEvent.recorded_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _status_for_device(
    db: Session,
    device: Device,
    enrollment: WorkstationEnrollment | None,
    now: datetime,
) -> str:
    has_token = has_device_credential(device)
    if enrollment is not None:
        if (
            enrollment.status == "PENDING"
            and enrollment.expires_at is not None
            and _as_utc(enrollment.expires_at) <= now
        ):
            enrollment.status = "FAILED"
            enrollment.enrollment_code_hash = None
            enrollment.expires_at = None
        if enrollment.status == "ACTIVE" and not has_token:
            return "REVOKED" if _latest_revocation(db, device.device_id) else "NOT_ENROLLED"
        if enrollment.status == "REVOKED" and has_token:
            return "ACTIVE"
        return enrollment.status
    if has_token:
        return "ACTIVE"
    if _latest_revocation(db, device.device_id) is not None:
        return "REVOKED"
    return "NOT_ENROLLED"


def create_workstation(
    db: Session,
    session: AdminSession,
    payload: WorkstationEnrollmentCreate,
) -> tuple[Device, str, datetime]:
    validate_device_identity_allowed(payload.device_id)
    if db.get(Device, payload.device_id) is not None:
        raise HTTPException(status_code=409, detail="Workstation ID is already registered")
    lab = db.get(Lab, payload.lab_id)
    if lab is None or not lab.active:
        raise HTTPException(status_code=404, detail="Active laboratory not found")
    _authorize_lab(db, session, lab)

    device = Device(
        device_id=payload.device_id,
        pc_number=payload.device_id,
        device_name=payload.device_name,
        hostname=payload.hostname,
        details=payload.details,
        lab_name=lab.name,
        lab_id=lab.lab_id,
        last_seen_at=None,
        device_token_hash=None,
        device_token_created_at=None,
    )
    code = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    enrollment = WorkstationEnrollment(
        device_id=device.device_id,
        lab_id=lab.lab_id,
        enrollment_code_hash=_hash_code(code),
        expires_at=now + ENROLLMENT_CODE_TTL,
        status="PENDING",
        created_by=session.admin_id,
    )
    db.add_all([device, enrollment])
    _record_admin_action(db, session, device, "WORKSTATION_ENROLLMENT_CREATE")
    try:
        commit_with_rollback(db)
    except IntegrityError:
        db.rollback()
        if db.get(Device, payload.device_id) is not None:
            raise HTTPException(status_code=409, detail="Workstation ID is already registered")
        raise
    db.refresh(device)
    if enrollment.expires_at is None:
        raise RuntimeError("New workstation enrollment has no expiry")
    return device, code, enrollment.expires_at


def issue_retry_code(
    db: Session,
    session: AdminSession,
    device: Device,
) -> tuple[WorkstationEnrollment, str]:
    if device.decommissioned_at is not None:
        raise HTTPException(status_code=410, detail="Workstation has been decommissioned")
    if device.lab_id is None:
        raise HTTPException(status_code=409, detail="Workstation has no canonical laboratory")
    _authorize_device(db, session, device)
    now = datetime.now(timezone.utc)
    enrollment = db.get(WorkstationEnrollment, device.device_id)
    status = _status_for_device(db, device, enrollment, now)
    if status == "ACTIVE" and has_device_credential(device):
        raise HTTPException(status_code=409, detail="Workstation is already enrolled")
    if status == "PENDING":
        raise HTTPException(status_code=409, detail="Enrollment code is still valid")

    code = secrets.token_urlsafe(32)
    if enrollment is None:
        if device.lab_id is None:
            raise HTTPException(status_code=409, detail="Workstation has no canonical laboratory")
        enrollment = WorkstationEnrollment(
            device_id=device.device_id,
            lab_id=device.lab_id,
            enrollment_code_hash=_hash_code(code),
            expires_at=now + ENROLLMENT_CODE_TTL,
            status="PENDING",
            created_by=session.admin_id,
        )
        db.add(enrollment)
    else:
        enrollment.lab_id = device.lab_id or enrollment.lab_id
        enrollment.enrollment_code_hash = _hash_code(code)
        enrollment.expires_at = now + ENROLLMENT_CODE_TTL
        enrollment.status = "PENDING"
        enrollment.created_by = session.admin_id
        enrollment.consumed_at = None

    # ENROLLING means the exchange may have succeeded while the Agent failed to
    # persist its token; a new admin-issued code invalidates that orphaned token.
    if status == "ENROLLING":
        clear_device_credential(device)
    _record_admin_action(db, session, device, "WORKSTATION_ENROLLMENT_RETRY")
    commit_with_rollback(db)
    db.refresh(enrollment)
    if enrollment.expires_at is None:
        raise RuntimeError("Retried workstation enrollment has no expiry")
    return enrollment, code


def update_workstation(
    db: Session,
    session: AdminSession,
    device: Device,
    payload: WorkstationUpdate,
) -> Device:
    validate_device_identity_allowed(device.device_id)
    if device.decommissioned_at is not None:
        raise HTTPException(status_code=410, detail="Workstation has been decommissioned")
    _authorize_device(db, session, device)
    lab = db.get(Lab, payload.lab_id)
    if lab is None or not lab.active:
        raise HTTPException(status_code=404, detail="Active laboratory not found")
    _authorize_lab(db, session, lab)

    enrollment = db.get(WorkstationEnrollment, device.device_id)
    status = _status_for_device(db, device, enrollment, datetime.now(timezone.utc))
    lab_changed = device.lab_id != lab.lab_id
    if lab_changed and (
        has_device_credential(device)
        or status in {"PENDING", "ENROLLING", "ACTIVE"}
    ):
        raise HTTPException(
            status_code=409,
            detail="Revoke the workstation credential and finish or cancel enrollment before changing laboratories",
        )

    device.device_name = payload.device_name
    device.hostname = payload.hostname
    device.details = payload.details
    device.lab_name = lab.name
    device.lab_id = lab.lab_id
    _record_admin_action(db, session, device, "WORKSTATION_UPDATE")
    if lab_changed:
        if enrollment is not None:
            enrollment.lab_id = lab.lab_id
        _record_admin_action(db, session, device, "WORKSTATION_LAB_ASSIGNMENT")
    commit_with_rollback(db)
    db.refresh(device)
    return device


def decommission_workstation(
    db: Session,
    session: AdminSession,
    device: Device,
) -> datetime:
    validate_device_identity_allowed(device.device_id)
    if device.decommissioned_at is not None:
        raise HTTPException(status_code=410, detail="Workstation has already been decommissioned")
    _authorize_device(db, session, device)
    now = datetime.now(timezone.utc)
    if has_device_credential(device):
        _record_admin_action(db, session, device, "DEVICE_TOKEN_REVOKE")
    _record_admin_action(db, session, device, "WORKSTATION_DECOMMISSION")
    clear_device_credential(device)
    device.decommissioned_at = now
    enrollment = db.get(WorkstationEnrollment, device.device_id)
    if enrollment is not None:
        enrollment.status = "REVOKED"
        enrollment.enrollment_code_hash = None
        enrollment.expires_at = None
    commit_with_rollback(db)
    return now


def exchange_enrollment_code(
    db: Session,
    device_id: str,
    code: str,
    lab_name: str | None = None,
) -> str:
    enrollment = db.get(WorkstationEnrollment, device_id)
    device = db.get(Device, device_id)
    if (
        enrollment is None
        or device is None
        or device.decommissioned_at is not None
        or not enrollment.enrollment_code_hash
    ):
        raise HTTPException(status_code=401, detail="Invalid or expired enrollment code")
    if not hmac.compare_digest(enrollment.enrollment_code_hash, _hash_code(code)):
        raise HTTPException(status_code=401, detail="Invalid or expired enrollment code")
    now = datetime.now(timezone.utc)
    if enrollment.status != "PENDING":
        raise HTTPException(status_code=409, detail="Enrollment code has already been used")
    if enrollment.expires_at is None or _as_utc(enrollment.expires_at) <= now:
        enrollment.status = "FAILED"
        enrollment.enrollment_code_hash = None
        enrollment.expires_at = None
        commit_with_rollback(db)
        raise HTTPException(status_code=410, detail="Enrollment code has expired")
    if device.lab_id != enrollment.lab_id or has_device_credential(device):
        raise HTTPException(status_code=409, detail="Workstation enrollment state is inconsistent")
    lab = db.get(Lab, enrollment.lab_id)
    if lab_name is not None:
        candidate_lab = lab_name.strip()
        allowed_labs = {
            value.strip()
            for value in (enrollment.lab_id, device.lab_name, lab.name if lab is not None else None)
            if isinstance(value, str) and value.strip()
        }
        if not candidate_lab or candidate_lab not in allowed_labs:
            logger.warning(
                "Rejected enrollment code exchange due to laboratory mismatch for device_id=%s",
                device_id,
                extra={"event_type": "workstation_enrollment", "device_id": device_id},
            )
            raise HTTPException(status_code=403, detail="Workstation laboratory does not match enrollment record")
    if lab is None or not lab.active:
        enrollment.status = "FAILED"
        enrollment.enrollment_code_hash = None
        enrollment.expires_at = None
        commit_with_rollback(db)
        raise HTTPException(status_code=410, detail="Assigned laboratory is unavailable")

    raw_token, token_hash = generate_device_token()
    claim = db.execute(
        update(WorkstationEnrollment)
        .where(
            WorkstationEnrollment.device_id == device_id,
            WorkstationEnrollment.lab_id == device.lab_id,
            WorkstationEnrollment.enrollment_code_hash == _hash_code(code),
            WorkstationEnrollment.status == "PENDING",
            WorkstationEnrollment.expires_at > now,
        )
        .values(
            status="ENROLLING",
            enrollment_code_hash=None,
            expires_at=None,
            consumed_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Enrollment code has already been used")

    assign_token = db.execute(
        update(Device)
        .where(
            Device.device_id == device_id,
            Device.lab_id == enrollment.lab_id,
            Device.device_token_hash.is_(None),
            Device.credential_hash.is_(None),
        )
        .values(
            device_token_hash=token_hash,
            device_token_created_at=now,
            credential_hash=token_hash,
            enrolled_at=func.coalesce(Device.enrolled_at, now),
        )
        .execution_options(synchronize_session=False)
    )
    if assign_token.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Workstation enrollment state is inconsistent")
    commit_with_rollback(db)
    return raw_token


def confirm_enrollment(db: Session, device: Device) -> None:
    if device.decommissioned_at is not None:
        raise HTTPException(status_code=410, detail="Workstation has been decommissioned")
    enrollment = db.get(WorkstationEnrollment, device.device_id)
    if enrollment is None:
        return
    if enrollment.lab_id != device.lab_id:
        raise HTTPException(status_code=403, detail="Workstation laboratory assignment changed")
    if enrollment.status == "ACTIVE":
        return
    if enrollment.status != "ENROLLING" or not has_device_credential(device):
        raise HTTPException(status_code=409, detail="Workstation enrollment is not awaiting confirmation")
    enrollment.status = "ACTIVE"
    commit_with_rollback(db)


def _serialize_workstation_status(
    db: Session,
    device: Device,
    enrollment: WorkstationEnrollment | None,
    now: datetime,
) -> dict[str, object]:
    status = _status_for_device(db, device, enrollment, now)
    return {
        "device_id": device.device_id,
        "pc_number": device.pc_number,
        "device_name": device.device_name,
        "hostname": device.hostname,
        "details": device.details,
        "lab_id": device.lab_id,
        "lab_name": device.lab_name,
        "status": status,
        "last_seen_at": device.last_seen_at,
        "expires_at": enrollment.expires_at if enrollment is not None and status == "PENDING" else None,
    }


def list_workstation_enrollments(
    db: Session,
    session: AdminSession,
) -> list[dict[str, object]]:
    query = db.query(Device).filter(
        Device.device_id != "WEB_DASHBOARD",
        Device.decommissioned_at.is_(None),
    )
    if session.role != "SUPER_ADMIN":
        assigned_labs = select(AdminLabAssignment.lab_id).where(
            AdminLabAssignment.admin_id == session.admin_id,
            AdminLabAssignment.active.is_(True),
        )
        query = query.filter(Device.lab_id.in_(assigned_labs))

    now = datetime.now(timezone.utc)
    results: list[dict[str, object]] = []
    changed = False
    for device in query.order_by(Device.pc_number).all():
        enrollment = db.get(WorkstationEnrollment, device.device_id)
        previous_status = enrollment.status if enrollment is not None else None
        serialized = _serialize_workstation_status(db, device, enrollment, now)
        changed = changed or (
            enrollment is not None and enrollment.status != previous_status
        )
        results.append(serialized)
    if changed:
        commit_with_rollback(db)
    return results


async def broadcast_workstation_enrollment_update(db: Session, device_id: str) -> None:
    """Broadcast sanitized workstation enrollment state transitions to authorized lab admins."""
    device = db.get(Device, device_id)
    if device is None:
        return
    enrollment = db.get(WorkstationEnrollment, device_id)
    now = datetime.now(timezone.utc)
    record = _serialize_workstation_status(db, device, enrollment, now)
    last_seen = record["last_seen_at"]
    expires_at = record["expires_at"]
    payload = {
        **record,
        "enrolled": has_device_credential(device),
        "last_seen_at": last_seen.isoformat() if isinstance(last_seen, datetime) else last_seen,
        "expires_at": expires_at.isoformat() if isinstance(expires_at, datetime) else expires_at,
    }
    try:
        from .connection_manager import manager

        await manager.broadcast(
            {
                "type": "workstation.enrollment_updated",
                "timestamp": now.isoformat(),
                "device_id": device.device_id,
                "lab_id": device.lab_id,
                "data": payload,
            },
            lab_id=device.lab_id,
        )
    except Exception:
        logger.debug("Failed broadcasting workstation enrollment update for device_id=%s", device_id)
