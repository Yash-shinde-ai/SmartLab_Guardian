import logging
import os
from datetime import datetime, timezone
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.database import commit_with_rollback, get_db
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    AuthorizationAuditEvent,
    Device,
    Lab,
    RestrictedApplication,
    SecurityEvent,
)
from ..schemas.alerts import AlertCreate
from ..schemas.security import (
    EffectiveRestrictedApplication,
    EffectiveRestrictedApplicationResponse,
    RestrictedApplicationCreate,
    RestrictedApplicationListResponse,
    RestrictedApplicationResponse,
    RestrictedApplicationUpdate,
    SecurityEventCreate,
    SecurityEventListResponse,
    SecurityEventResponse,
)
from ..services.alert_service import AlertDeviceNotFound, AlertLabMismatch, AlertLabNotFound, AlertService
from ..services.activity_attribution import attribute_activity
from ..services.device_auth import require_device
from .agent_control import current_policy, split_list
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1/security", tags=["security"])
logger = logging.getLogger("backend.security")


def _canonical_device_lab(db: Session, device: Device) -> Lab | None:
    if device.lab_id:
        lab = db.get(Lab, device.lab_id)
        if lab is not None:
            return lab
    lab_name = (device.lab_name or "").strip()
    if not lab_name:
        return None
    return db.get(Lab, lab_name) or db.query(Lab).filter_by(name=lab_name).first()


def _audit_policy_access(
    db: Session,
    session: AdminSession,
    action: str,
    resource_id: str,
    lab_ids: list[str],
) -> None:
    resource_type = f"RESTRICTED_APP_{action}"
    for lab_id in sorted(set(lab_ids)):
        db.add(
            AuthorizationAuditEvent(
                event_id=str(uuid4()),
                admin_id=session.admin_id,
                resource_type=resource_type,
                resource_id=resource_id,
                resource_lab_id=lab_id,
                result="ALLOWED",
            )
        )
    if not lab_ids:
        logger.info(
            "Restricted application action=%s resource_id=%s actor_id=%s has no lab audit target",
            action,
            resource_id,
            session.admin_id,
        )


def _policy_audit_labs(db: Session, session: AdminSession, lab_id: str | None) -> list[str]:
    if lab_id is not None:
        return [lab_id]
    if session.role == "SUPER_ADMIN":
        return [row[0] for row in db.query(Lab.lab_id).order_by(Lab.lab_id).all()]
    return [
        row[0]
        for row in db.query(AdminLabAssignment.lab_id)
        .filter_by(admin_id=session.admin_id, active=True)
        .order_by(AdminLabAssignment.lab_id)
        .all()
    ]


def _assert_policy_scope(
    db: Session,
    session: AdminSession,
    lab_id: str | None,
    resource_id: str,
    *,
    allow_global_read: bool = False,
) -> None:
    if lab_id is None:
        if session.role == "SUPER_ADMIN":
            return
        if allow_global_read and session.role == "LAB_ADMIN":
            assignment = (
                db.query(AdminLabAssignment.assignment_id)
                .filter_by(admin_id=session.admin_id, active=True)
                .first()
            )
            if assignment is not None:
                return
        raise HTTPException(status_code=403, detail="Only a super administrator can manage all-labs policies")
    if db.get(Lab, lab_id) is None:
        raise HTTPException(status_code=404, detail="Laboratory not found")
    require_lab_access(
        session,
        lab_id,
        db,
        resource_type="RESTRICTED_APPLICATION",
        resource_id=resource_id,
    )


def _check_duplicate_policy(
    db: Session,
    process_name: str,
    lab_id: str | None,
    exclude_id: str | None = None,
) -> None:
    query = db.query(RestrictedApplication).filter(
        RestrictedApplication.process_name == process_name,
        RestrictedApplication.lab_id.is_(None) if lab_id is None else RestrictedApplication.lab_id == lab_id,
    )
    if exclude_id is not None:
        query = query.filter(RestrictedApplication.id != exclude_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail="A policy for this process already exists in this scope")


@router.get("/restricted-applications/effective", response_model=EffectiveRestrictedApplicationResponse)
def get_effective_restricted_applications(
    response: Response,
    device: Annotated[Device, Depends(require_device)],
    db: Session = Depends(get_db),
) -> EffectiveRestrictedApplicationResponse:
    lab = _canonical_device_lab(db, device)
    if lab is None:
        raise HTTPException(status_code=409, detail="Workstation laboratory is unavailable")

    rows = (
        db.query(RestrictedApplication)
        .filter(
            RestrictedApplication.enabled.is_(True),
            or_(
                RestrictedApplication.lab_id.is_(None),
                RestrictedApplication.lab_id == lab.lab_id,
            ),
        )
        .order_by(
            case((RestrictedApplication.lab_id == lab.lab_id, 0), else_=1),
            RestrictedApplication.process_name,
        )
        .all()
    )
    items: dict[str, EffectiveRestrictedApplication] = {}
    for row in rows:
        items.setdefault(
            row.process_name,
            EffectiveRestrictedApplication(policy_id=row.id, process_name=row.process_name),
        )
    monitoring_policy = current_policy(db, lab.lab_id, datetime.now(timezone.utc))
    if monitoring_policy is not None:
        for app_name in split_list(monitoring_policy.restricted_applications):
            normalized = app_name.strip().lower()
            if normalized:
                items.setdefault(
                    normalized,
                    EffectiveRestrictedApplication(
                        policy_id=f"policy:{monitoring_policy.policy_id}",
                        process_name=normalized,
                    ),
                )
    if lab.exam_mode:
        for app_name in split_list(lab.exam_restricted_applications):
            normalized = app_name.strip().lower()
            if normalized:
                items.setdefault(
                    normalized,
                    EffectiveRestrictedApplication(
                        policy_id=f"exam:{lab.lab_id}",
                        process_name=normalized,
                    ),
                )
    for app_name in os.getenv("SMARTLAB_RESTRICTED_APPS", "").split(","):
        normalized = app_name.strip().lower()
        if normalized:
            items.setdefault(
                normalized,
                EffectiveRestrictedApplication(
                    policy_id="env:restricted_apps",
                    process_name=normalized,
                ),
            )
    response.headers["Cache-Control"] = "no-store, private"
    return EffectiveRestrictedApplicationResponse(lab_id=lab.lab_id, items=list(items.values()))


@router.get("/restricted-applications", response_model=RestrictedApplicationListResponse)
def list_restricted_applications(
    lab_id: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> RestrictedApplicationListResponse:
    _assert_policy_scope(db, session, lab_id, "collection", allow_global_read=True)

    query = db.query(RestrictedApplication)
    if session.role != "SUPER_ADMIN":
        assigned_lab_ids = [
            row[0]
            for row in db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .all()
        ]
        query = query.filter(
            or_(
                RestrictedApplication.lab_id.is_(None),
                RestrictedApplication.lab_id.in_(assigned_lab_ids),
            )
        )
    if lab_id is not None:
        query = query.filter(
            or_(RestrictedApplication.lab_id.is_(None), RestrictedApplication.lab_id == lab_id)
        )

    total = query.count()
    rows = (
        query.order_by(RestrictedApplication.process_name, RestrictedApplication.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    audit_labs = (
        [lab_id]
        if lab_id is not None
        else _policy_audit_labs(db, session, None)
    )
    _audit_policy_access(db, session, "READ", "collection", audit_labs)
    commit_with_rollback(db)
    return RestrictedApplicationListResponse(items=rows, total=total, limit=limit, offset=offset)


@router.post(
    "/restricted-applications",
    response_model=RestrictedApplicationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_restricted_application(
    payload: RestrictedApplicationCreate,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> RestrictedApplicationResponse:
    _assert_policy_scope(db, session, payload.lab_id, "new")
    _check_duplicate_policy(db, payload.process_name, payload.lab_id)
    policy = RestrictedApplication(
        id=str(uuid4()),
        lab_id=payload.lab_id,
        process_name=payload.process_name,
        display_name=payload.display_name,
        category=payload.category,
        enabled=payload.enabled,
        created_by=session.admin_id,
    )
    db.add(policy)
    db.flush()
    _audit_policy_access(
        db,
        session,
        "CREATE",
        policy.id,
        _policy_audit_labs(db, session, policy.lab_id),
    )
    commit_with_rollback(db)
    db.refresh(policy)
    return policy


@router.get(
    "/restricted-applications/{policy_id}",
    response_model=RestrictedApplicationResponse,
)
def get_restricted_application(
    policy_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> RestrictedApplicationResponse:
    policy = db.get(RestrictedApplication, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Restricted application policy not found")
    _assert_policy_scope(db, session, policy.lab_id, policy.id, allow_global_read=True)
    _audit_policy_access(
        db,
        session,
        "READ",
        policy.id,
        _policy_audit_labs(db, session, policy.lab_id),
    )
    commit_with_rollback(db)
    return policy


@router.patch(
    "/restricted-applications/{policy_id}",
    response_model=RestrictedApplicationResponse,
)
def update_restricted_application(
    policy_id: str,
    payload: RestrictedApplicationUpdate,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> RestrictedApplicationResponse:
    policy = db.get(RestrictedApplication, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Restricted application policy not found")
    _assert_policy_scope(db, session, policy.lab_id, policy.id)

    changes = payload.model_dump(exclude_unset=True)
    if any(changes.get(key) is None for key in ("process_name", "display_name", "category", "enabled") if key in changes):
        raise HTTPException(status_code=422, detail="Non-nullable policy fields cannot be cleared")
    original_lab_id = policy.lab_id
    target_lab_id = changes.get("lab_id", original_lab_id)
    _assert_policy_scope(db, session, target_lab_id, policy.id)

    target_process_name = changes.get("process_name", policy.process_name)
    _check_duplicate_policy(db, target_process_name, target_lab_id, exclude_id=policy.id)
    audit_labs = set(_policy_audit_labs(db, session, original_lab_id))
    audit_labs.update(_policy_audit_labs(db, session, target_lab_id))
    for key, value in changes.items():
        setattr(policy, key, value)
    _audit_policy_access(
        db,
        session,
        "UPDATE",
        policy.id,
        sorted(audit_labs),
    )
    commit_with_rollback(db)
    db.refresh(policy)
    return policy


@router.delete("/restricted-applications/{policy_id}")
def delete_restricted_application(
    policy_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> dict[str, str]:
    policy = db.get(RestrictedApplication, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Restricted application policy not found")
    _assert_policy_scope(db, session, policy.lab_id, policy.id)
    audit_labs = _policy_audit_labs(db, session, policy.lab_id)
    db.delete(policy)
    _audit_policy_access(db, session, "DELETE", policy_id, audit_labs)
    commit_with_rollback(db)
    return {"status": "deleted", "id": policy_id}


@router.post("/events", status_code=status.HTTP_202_ACCEPTED)
async def receive_security_event(
    payload: SecurityEventCreate,
    response: Response,
    device: Annotated[Device, Depends(require_device)],
    db: Session = Depends(get_db),
) -> dict[str, str]:
    event_id = str(payload.event_id)
    existing = db.get(SecurityEvent, event_id)
    if existing is not None:
        if existing.device_id != device.device_id:
            raise HTTPException(status_code=409, detail="Event identifier is already in use")
        return {"status": "already_accepted", "event_id": event_id}

    lab = _canonical_device_lab(db, device)
    if lab is None:
        raise HTTPException(status_code=409, detail="Workstation laboratory is unavailable")
    now = datetime.now(timezone.utc)
    policy = db.get(RestrictedApplication, payload.details.policy_id)
    policy_valid = bool(
        policy is not None
        and policy.process_name == payload.details.process_name
        and policy.lab_id in {None, lab.lab_id}
    )
    if not policy_valid:
        pid = payload.details.policy_id
        pname = payload.details.process_name
        if pid == f"exam:{lab.lab_id}" and lab.exam_mode:
            policy_valid = pname in {item.strip().lower() for item in split_list(lab.exam_restricted_applications)}
        elif pid.startswith("policy:"):
            monitoring_policy = current_policy(db, lab.lab_id, now)
            policy_valid = bool(
                monitoring_policy is not None
                and pid == f"policy:{monitoring_policy.policy_id}"
                and pname in {item.strip().lower() for item in split_list(monitoring_policy.restricted_applications)}
            )
        elif pid == "env:restricted_apps":
            policy_valid = pname in {
                item.strip().lower() for item in os.getenv("SMARTLAB_RESTRICTED_APPS", "").split(",") if item.strip()
            }
    if not policy_valid:
        raise HTTPException(status_code=422, detail="Violation does not match a policy for this workstation")
    event = SecurityEvent(
        id=event_id,
        device_id=device.device_id,
        lab_id=lab.lab_id,
        event_type=payload.event_type,
        severity=payload.severity,
        subject_username=payload.subject_username,
        details=payload.details.model_dump(exclude_none=True),
        occurred_at=payload.occurred_at.astimezone(timezone.utc),
        received_at=now,
    )
    db.add(event)
    activity_attribution = attribute_activity(
        db,
        source_type="SECURITY_EVENT",
        source_event_id=event.id,
        event_type=event.event_type,
        device=device,
        occurred_at=event.occurred_at,
        received_at=now,
        details=event.details,
        subject_username=event.subject_username,
        severity=event.severity,
    )
    alert_payload = AlertCreate(
        device_id=device.device_id,
        lab_id=lab.lab_id,
        title="Restricted application detected",
        description=f"A restricted application was detected on workstation {device.pc_number}.",
        severity=payload.severity,
        category="Security",
        source="Workstation Agent",
        system_decision="APP_VIOLATION",
    )
    try:
        alert = await AlertService.create_alert(
            db,
            alert_payload,
            deduplicate_minutes=10,
            recipient_roles={"LAB_ADMIN", "SUPER_ADMIN"},
        )
        activity_attribution.alert_id = alert.alert_id
        commit_with_rollback(db)
    except (AlertDeviceNotFound, AlertLabMismatch, AlertLabNotFound) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Could not create a lab-scoped security alert") from exc
    except IntegrityError:
        db.rollback()
        duplicate = db.get(SecurityEvent, event_id)
        if duplicate is not None and duplicate.device_id == device.device_id:
            return {"status": "already_accepted", "event_id": event_id}
        raise

    response.headers["Cache-Control"] = "no-store, private"
    return {
        "status": "accepted",
        "event_id": event_id,
        "alert_id": alert.alert_id,
    }


@router.get("/events", response_model=SecurityEventListResponse)
def list_security_events(
    lab_id: str | None = Query(default=None, max_length=100),
    device_id: str | None = Query(default=None, max_length=100),
    event_type: str | None = Query(default=None, max_length=50),
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> SecurityEventListResponse:
    normalized_start = start_time.replace(tzinfo=timezone.utc) if (start_time and start_time.tzinfo is None) else (start_time.astimezone(timezone.utc) if start_time else None)
    normalized_end = end_time.replace(tzinfo=timezone.utc) if (end_time and end_time.tzinfo is None) else (end_time.astimezone(timezone.utc) if end_time else None)
    if normalized_start and normalized_end and normalized_start > normalized_end:
        raise HTTPException(status_code=400, detail="start_time must be earlier than or equal to end_time")

    query = db.query(SecurityEvent)
    if session.role != "SUPER_ADMIN":
        assigned_lab_ids = [
            row[0]
            for row in db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .all()
        ]
        if not assigned_lab_ids:
            return SecurityEventListResponse(items=[], total=0, limit=limit, offset=offset)
        query = query.filter(SecurityEvent.lab_id.in_(assigned_lab_ids))

    if lab_id is not None:
        if db.get(Lab, lab_id) is None:
            raise HTTPException(status_code=404, detail="Laboratory not found")
        require_lab_access(session, lab_id, db, "SECURITY_EVENT", "collection")
        query = query.filter(SecurityEvent.lab_id == lab_id)

    if device_id is not None:
        device = db.get(Device, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        device_lab = _canonical_device_lab(db, device)
        if device_lab is None:
            raise HTTPException(status_code=409, detail="Workstation laboratory is unavailable")
        require_lab_access(session, device_lab.lab_id, db, "SECURITY_EVENT", device_id)
        if lab_id is not None and device_lab.lab_id != lab_id:
            raise HTTPException(status_code=400, detail="Device does not belong to the requested laboratory")
        query = query.filter(SecurityEvent.device_id == device_id)

    if event_type is not None:
        query = query.filter(SecurityEvent.event_type == event_type)
    if normalized_start is not None:
        query = query.filter(SecurityEvent.occurred_at >= normalized_start)
    if normalized_end is not None:
        query = query.filter(SecurityEvent.occurred_at <= normalized_end)

    total = query.with_entities(func.count(SecurityEvent.id)).scalar() or 0
    rows = (
        query.order_by(SecurityEvent.occurred_at.desc(), SecurityEvent.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    can_view_username = session.role in {"LAB_ADMIN", "SUPER_ADMIN"}
    return SecurityEventListResponse(
        items=[
            SecurityEventResponse(
                id=row.id,
                device_id=row.device_id,
                lab_id=row.lab_id,
                event_type=row.event_type,
                severity=row.severity,
                subject_username=row.subject_username if can_view_username else None,
                details=row.details,
                occurred_at=row.occurred_at,
                received_at=row.received_at,
            )
            for row in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
