from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..models.models import Device, ShutdownEvent, MonitoringPolicy
from ..schemas.shutdown import ShutdownCancelRequest, ShutdownEventCreate, ShutdownEventResponse, ShutdownStatusResponse
from .auth import get_db, require_lab_access, require_roles, require_session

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


@router.get("/devices/{device_id}/shutdown-status", response_model=ShutdownStatusResponse)
def get_shutdown_status(device_id: str, db: Session = Depends(get_db), _session=Depends(require_session)):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    
    event = db.query(ShutdownEvent).filter_by(device_id=device_id).order_by(ShutdownEvent.created_at.desc(), ShutdownEvent.candidate_at.desc(), ShutdownEvent.event_id.desc()).first()
    if event is None or event.status in ("COMPLETED", "FAILED", "CANCELLED", "NOT_ELIGIBLE"):
        return ShutdownStatusResponse(device_id=device_id, status="NOT_ELIGIBLE" if not event else event.status)
    
    # Calculate remaining time if in warning or countdown
    remaining_seconds = None
    if event.status in ("WARNING", "COUNTDOWN") and event.policy_id:
        policy = db.get(MonitoringPolicy, event.policy_id)
        started = event.countdown_started_at or event.warning_started_at
        if policy and started:
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            elapsed = (datetime.now(timezone.utc) - started).total_seconds()
            remaining_seconds = max(0, policy.warning_duration_seconds - max(0, int(elapsed)))
            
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
def list_shutdown_events(device_id: str, db: Session = Depends(get_db), _session=Depends(require_session)):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    
    events = db.query(ShutdownEvent).filter_by(device_id=device_id).order_by(ShutdownEvent.created_at.desc()).all()
    return events
