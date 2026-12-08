from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException

from ..core.agent_auth import check_agent_token
from sqlalchemy.orm import Session

from ..models.models import AdminSession, ApplicationUsage, Device, DeviceSession, FileActivity, WebActivity
from ..schemas.monitoring import FileActivityCreate, WebActivityCreate
from .auth import device_or_404, get_db, require_lab_access, require_session

router = APIRouter(prefix="/api/v1")


def validate_context(db: Session, device_id: str, session_id: str) -> None:
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device is not registered")
    session = db.get(DeviceSession, session_id)
    if session is None or session.device_id != device_id:
        raise HTTPException(status_code=404, detail="Device session not found")


@router.post("/web-activity", status_code=202)
def receive_web_activity(payload: WebActivityCreate, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
    validate_context(db, payload.device_id, payload.device_session_id)
    if db.query(WebActivity).filter_by(event_id=payload.event_id).first() is not None:
        return {"status": "already_accepted"}
    values = payload.model_dump()
    values["timestamp"] = datetime.fromtimestamp(values["timestamp"], timezone.utc)
    db.add(WebActivity(**values))
    db.commit()
    return {"status": "accepted"}


@router.post("/file-activity", status_code=202)
def receive_file_activity(payload: FileActivityCreate, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
    validate_context(db, payload.device_id, payload.device_session_id)
    if db.query(FileActivity).filter_by(event_id=payload.event_id).first() is not None:
        return {"status": "already_accepted"}
    values = payload.model_dump()
    values["timestamp"] = datetime.fromtimestamp(values["timestamp"], timezone.utc)
    db.add(FileActivity(**values))
    db.commit()
    return {"status": "accepted"}


@router.get("/devices/{device_id}/web-activity")
def get_web_activity(device_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_session)) -> list[dict[str, object]]:
    device = device_or_404(db, device_id)
    require_lab_access(session, device.lab_id or device.lab_name, db, "DEVICE", device_id)
    rows = db.query(WebActivity).filter_by(device_id=device_id).order_by(WebActivity.timestamp.desc()).limit(100).all()
    return [{"event_id": row.event_id, "device_id": row.device_id, "device_session_id": row.device_session_id, "browser": row.browser, "domain": row.domain, "url_path": row.url_path, "timestamp": row.timestamp} for row in rows]


@router.get("/devices/{device_id}/file-activity")
def get_file_activity(device_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_session)) -> list[dict[str, object]]:
    device = device_or_404(db, device_id)
    require_lab_access(session, device.lab_id or device.lab_name, db, "DEVICE", device_id)
    rows = db.query(FileActivity).filter_by(device_id=device_id).order_by(FileActivity.timestamp.desc()).limit(100).all()
    return [{"event_id": row.event_id, "device_id": row.device_id, "device_session_id": row.device_session_id, "timestamp": row.timestamp, "operation": row.operation, "file_name": row.file_name, "file_extension": row.file_extension, "directory": row.directory, "process_name": row.process_name} for row in rows]


@router.get("/devices/{device_id}/applications")
def get_applications(device_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_session)) -> list[dict[str, object]]:
    device = device_or_404(db, device_id)
    require_lab_access(session, device.lab_id or device.lab_name, db, "DEVICE", device_id)
    rows = db.query(ApplicationUsage).filter_by(device_id=device_id).order_by(ApplicationUsage.started_at.desc()).limit(100).all()
    return [{"event_id": row.event_id, "device_id": row.device_id, "device_session_id": row.device_session_id, "process_name": row.process_name, "started_at": row.started_at, "ended_at": row.ended_at, "duration_seconds": row.duration_seconds} for row in rows]
