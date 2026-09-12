from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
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


@router.post("/shutdown-events", status_code=202)
def record_shutdown_event(payload: ShutdownEventCreate, db: Session = Depends(get_db)):
    _device(db, payload.device_id)
    if db.get(ShutdownEvent, payload.event_id) is not None:
        return {"status": "already_accepted"}
    
    event_data = payload.model_dump()
    db.add(ShutdownEvent(**event_data, created_at=datetime.now(timezone.utc)))
    db.commit()
    return {"status": "accepted"}


@router.get("/devices/{device_id}/shutdown-status", response_model=ShutdownStatusResponse)
def get_shutdown_status(device_id: str, db: Session = Depends(get_db), _session=Depends(require_session)):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    
    event = db.query(ShutdownEvent).filter_by(device_id=device_id).order_by(ShutdownEvent.created_at.desc()).first()
    if event is None or event.status in ("COMPLETED", "FAILED", "CANCELLED", "NOT_ELIGIBLE"):
        return ShutdownStatusResponse(device_id=device_id, status="NOT_ELIGIBLE" if not event else event.status)
    
    # Calculate remaining time if in warning or countdown
    remaining_seconds = None
    if event.status in ("WARNING", "COUNTDOWN") and event.policy_id:
        policy = db.get(MonitoringPolicy, event.policy_id)
        if policy and event.countdown_started_at:
            elapsed = (datetime.now(timezone.utc) - event.countdown_started_at.replace(tzinfo=timezone.utc)).total_seconds()
            # We don't have the exact countdown time from the agent here if it's dynamic, but we can return None or a rough estimate.
            # The UI can just show the status. 
            pass
            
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
    
    event = db.query(ShutdownEvent).filter_by(device_id=device_id).order_by(ShutdownEvent.created_at.desc()).first()
    if event is None or event.status in ("COMPLETED", "FAILED", "CANCELLED", "NOT_ELIGIBLE", "EXECUTING"):
        raise HTTPException(status_code=400, detail="No active shutdown to cancel")
    
    event.status = "CANCELLED"
    event.cancelled_at = datetime.now(timezone.utc)
    event.cancellation_reason = payload.reason
    db.commit()
    
    return {"status": "CANCELLED"}


@router.get("/devices/{device_id}/shutdown-events", response_model=list[ShutdownEventResponse])
def list_shutdown_events(device_id: str, db: Session = Depends(get_db), _session=Depends(require_session)):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    
    events = db.query(ShutdownEvent).filter_by(device_id=device_id).order_by(ShutdownEvent.created_at.desc()).all()
    return events
