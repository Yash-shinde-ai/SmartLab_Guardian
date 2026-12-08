from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..models.models import ApplicationUsage, Device, DeviceSession, FileActivity, WebActivity
from ..schemas.monitoring import FileActivityCreate, WebActivityCreate
from ..core.database import commit_with_rollback, get_db
from ..services.device_auth import require_device, require_device_for_id
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1")


def validate_context(db: Session, device_id: str, session_id: str) -> None:
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device is not registered")
    session = db.get(DeviceSession, session_id)
    if session is None or session.device_id != device_id:
        raise HTTPException(status_code=404, detail="Device session not found")


@router.post("/web-activity", status_code=202)
def receive_web_activity(
    payload: WebActivityCreate,
    authenticated_device=Depends(require_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    require_device_for_id(authenticated_device, payload.device_id)
    validate_context(db, payload.device_id, payload.device_session_id)
    if db.query(WebActivity).filter_by(event_id=payload.event_id).first() is not None:
        return {"status": "already_accepted"}
    values = payload.model_dump()
    values["timestamp"] = datetime.fromtimestamp(values["timestamp"], timezone.utc)
    db.add(WebActivity(**values))
    commit_with_rollback(db)
    return {"status": "accepted"}


@router.post("/file-activity", status_code=202)
def receive_file_activity(
    payload: FileActivityCreate,
    authenticated_device=Depends(require_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    require_device_for_id(authenticated_device, payload.device_id)
    validate_context(db, payload.device_id, payload.device_session_id)
    if db.query(FileActivity).filter_by(event_id=payload.event_id).first() is not None:
        return {"status": "already_accepted"}
    values = payload.model_dump()
    values["timestamp"] = datetime.fromtimestamp(values["timestamp"], timezone.utc)
    db.add(FileActivity(**values))
    commit_with_rollback(db)
    return {"status": "accepted"}


@router.get("/devices/{device_id}/web-activity")
def get_web_activity(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> list[dict[str, object]]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    require_lab_access(session, device.lab_id or device.lab_name, db, "WEB_ACTIVITY", device_id)
    rows = (
        db.query(WebActivity)
        .filter_by(device_id=device_id)
        .order_by(WebActivity.timestamp)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [{"event_id": row.event_id, "device_id": row.device_id, "device_session_id": row.device_session_id, "browser": row.browser, "domain": row.domain, "url_path": row.url_path, "timestamp": row.timestamp} for row in rows]


@router.get("/devices/{device_id}/file-activity")
def get_file_activity(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> list[dict[str, object]]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    require_lab_access(session, device.lab_id or device.lab_name, db, "FILE_ACTIVITY", device_id)
    rows = (
        db.query(FileActivity)
        .filter_by(device_id=device_id)
        .order_by(FileActivity.timestamp)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [{"event_id": row.event_id, "device_id": row.device_id, "device_session_id": row.device_session_id, "timestamp": row.timestamp, "operation": row.operation, "file_name": row.file_name, "file_extension": row.file_extension, "directory": row.directory, "process_name": row.process_name} for row in rows]


@router.get("/devices/{device_id}/applications")
def get_applications(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> list[dict[str, object]]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    require_lab_access(session, device.lab_id or device.lab_name, db, "APPLICATION_ACTIVITY", device_id)
    rows = (
        db.query(ApplicationUsage)
        .filter_by(device_id=device_id)
        .order_by(ApplicationUsage.started_at)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [{"event_id": row.event_id, "device_id": row.device_id, "device_session_id": row.device_session_id, "process_name": row.process_name, "started_at": row.started_at, "ended_at": row.ended_at, "duration_seconds": row.duration_seconds} for row in rows]
