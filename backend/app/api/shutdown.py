from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..core.database import commit_with_rollback
from ..models.models import Device, ShutdownEvent, MonitoringPolicy
from ..schemas.shutdown import ShutdownCancelRequest, ShutdownEventCreate, ShutdownEventResponse, ShutdownStatusResponse
from ..services.device_sessions import resolve_device_session_id
from ..services.device_auth import require_device, require_device_for_id
from ..core.database import get_db
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1")


def _device(db: Session, device_id: str) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


def _device_lab(device: Device) -> str:
    return device.lab_id or device.lab_name


def _authorize_resource(db: Session, session, lab_id: str, resource_type: str, resource_id: str) -> None:
    require_lab_access(session, lab_id, db, resource_type, resource_id)


@router.post("/shutdown-events", status_code=202)
def record_shutdown_event(
    payload: ShutdownEventCreate,
    authenticated_device=Depends(require_device),
    db: Session = Depends(get_db),
):
    require_device_for_id(authenticated_device, payload.device_id)
    _device(db, payload.device_id)
    if db.get(ShutdownEvent, payload.event_id) is not None:
        return {"status": "already_accepted"}

    event_data = payload.model_dump()
    event_data["device_session_id"] = resolve_device_session_id(
        db,
        payload.device_id,
        payload.device_session_id,
        allow_inactive=False,
    )
    db.add(ShutdownEvent(**event_data, created_at=datetime.now(timezone.utc)))
    commit_with_rollback(db)
    return {"status": "accepted"}
@router.get("/devices/{device_id}/shutdown-status", response_model=ShutdownStatusResponse)
def get_shutdown_status(device_id: str, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    event = (
        db.query(ShutdownEvent)
        .filter_by(device_id=device_id)
        .order_by(
            ShutdownEvent.created_at.desc(),
            ShutdownEvent.candidate_at.desc(),
            ShutdownEvent.event_id.desc(),
        )
        .first()
    )
    if event is None or event.status in ("COMPLETED", "FAILED", "CANCELLED", "NOT_ELIGIBLE"):
        return ShutdownStatusResponse(device_id=device_id, status="NOT_ELIGIBLE" if not event else event.status)

    remaining_seconds = None
    policy = db.get(MonitoringPolicy, event.policy_id) if event.policy_id else None
    warning_duration = getattr(policy, "warning_duration_seconds", None) if policy else None
    if event.status in ("WARNING", "COUNTDOWN"):
        anchor = event.countdown_started_at or event.warning_started_at
        if anchor is not None and warning_duration is not None:
            anchor_utc = anchor.replace(tzinfo=timezone.utc) if anchor.tzinfo is None else anchor.astimezone(timezone.utc)
            elapsed = (datetime.now(timezone.utc) - anchor_utc).total_seconds()
            remaining_seconds = max(0, warning_duration - max(0, int(elapsed)))
    return ShutdownStatusResponse(
        device_id=device_id,
        status=event.status,
        remaining_seconds=remaining_seconds,
        reason=event.reason,
        warning_started_at=event.warning_started_at,
        countdown_started_at=event.countdown_started_at
    )


@router.post("/devices/{device_id}/shutdown/cancel")
def cancel_shutdown(device_id: str, payload: ShutdownCancelRequest, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    
    event = db.query(ShutdownEvent).filter_by(device_id=device_id).order_by(ShutdownEvent.created_at.desc(), ShutdownEvent.candidate_at.desc(), ShutdownEvent.event_id.desc()).first()
    if event is None:
        raise HTTPException(status_code=400, detail="No active shutdown to cancel")
    cancelled = db.execute(
        update(ShutdownEvent)
        .where(ShutdownEvent.event_id == event.event_id, ShutdownEvent.status.in_(("CANDIDATE", "WARNING", "COUNTDOWN")))
        .values(status="CANCELLED", cancelled_at=datetime.now(timezone.utc), cancellation_reason=payload.reason)
    )
    if cancelled.rowcount != 1:
        raise HTTPException(status_code=409, detail="The shutdown is no longer eligible for cancellation")
    db.commit()
    
    return {"status": "CANCELLED"}


@router.get("/devices/{device_id}/shutdown-events", response_model=list[ShutdownEventResponse])
def list_shutdown_events(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    
    events = (
        db.query(ShutdownEvent)
        .filter_by(device_id=device_id)
        .order_by(ShutdownEvent.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return events
