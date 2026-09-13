from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core.database import SessionLocal
from .models.models import ApplicationUsage, AdminAccount, AdminLabAssignment, DecisionEvent, Device, DeviceSession, Lab, PCTelemetry, WorkstationStateHistory
from .schemas.device_sessions import DeviceSessionCreate, DeviceSessionEnd
from .schemas.schemas import (
    ActivityCreate,
    ApplicationSessionCreate,
    DeviceActivityResponse,
    DeviceDashboardResponse,
    DeviceRegister,
    DeviceResponse,
    DeviceTelemetryResponse,
    TelemetryCreate,
)
from .api.monitoring import router as monitoring_router
from .api.auth import require_lab_access, require_session, router as auth_router
from .api.decision import router as decision_router
from .api.shutdown import router as shutdown_router

app = FastAPI(title="SmartLab Guardian API", version="0.1.0")
app.include_router(monitoring_router)
app.include_router(auth_router)
app.include_router(decision_router)
app.include_router(shutdown_router)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/devices/register", response_model=DeviceResponse)
def register_device(payload: DeviceRegister, db: Session = Depends(get_db)) -> Device:
    lab = db.get(Lab, payload.lab_name) or db.query(Lab).filter_by(name=payload.lab_name).first()
    if lab is None:
        lab = Lab(lab_id=payload.lab_name, name=payload.lab_name)
        db.add(lab)
        db.flush()
    device = db.get(Device, payload.device_id)
    if device is None:
        device = Device(**payload.model_dump(), lab_id=lab.lab_id)
        db.add(device)
    else:
        for key, value in payload.model_dump().items():
            setattr(device, key, value)
        device.lab_id = lab.lab_id
    device.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(device)
    return device


def ensure_device(db: Session, device_id: str) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device is not registered")
    device.last_seen_at = datetime.now(timezone.utc)
    return device


@app.post("/api/v1/device-sessions")
def start_device_session(payload: DeviceSessionCreate, db: Session = Depends(get_db)) -> dict[str, int | str]:
    ensure_device(db, payload.device_id)
    existing = db.get(DeviceSession, payload.session_id)
    if existing is not None:
        return {"session_id": existing.session_id, "status": existing.status}
    session = DeviceSession(session_id=payload.session_id, device_id=payload.device_id, mode=payload.mode, status="active")
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"session_id": session.session_id, "status": session.status}


@app.post("/api/v1/device-sessions/{session_id}/end")
def end_device_session(session_id: str, payload: DeviceSessionEnd, db: Session = Depends(get_db)) -> dict[str, str]:
    session = db.get(DeviceSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Device session not found")
    session.ended_at = datetime.fromtimestamp(payload.ended_at, timezone.utc)
    session.duration_seconds = max(0.0, (session.ended_at - session.started_at.replace(tzinfo=timezone.utc)).total_seconds())
    session.status = payload.status
    db.commit()
    return {"status": "updated"}


@app.post("/api/v1/telemetry", status_code=202)
def receive_telemetry(payload: TelemetryCreate, db: Session = Depends(get_db)) -> dict[str, str]:
    ensure_device(db, payload.device_id)
    values = payload.model_dump()
    values["collected_at"] = datetime.fromtimestamp(values["collected_at"], timezone.utc)
    existing = db.query(PCTelemetry).filter_by(event_id=payload.event_id).first()
    if existing is not None:
        return {"status": "already_accepted"}
    db.add(PCTelemetry(**values))
    db.commit()
    return {"status": "accepted"}


@app.get("/api/v1/devices", response_model=list[DeviceDashboardResponse])
def list_devices(db: Session = Depends(get_db), session=Depends(require_session)) -> list[dict[str, object]]:
    if session.role == "SUPER_ADMIN":
        devices = db.query(Device).order_by(Device.pc_number).all()
    elif session.role in {"LAB_ADMIN", "FACULTY"}:
        lab_ids = select(AdminLabAssignment.lab_id).where(AdminLabAssignment.admin_id == session.admin_id, AdminLabAssignment.active.is_(True))
        devices = db.query(Device).filter(Device.lab_id.in_(lab_ids)).order_by(Device.pc_number).all()
    else:
        raise HTTPException(status_code=403, detail="Insufficient role")

    response: list[dict[str, object]] = []
    for device in devices:
        telemetry = db.query(PCTelemetry).filter_by(device_id=device.device_id).order_by(PCTelemetry.collected_at.desc()).first()
        activity = db.query(WorkstationStateHistory).filter_by(device_id=device.device_id).order_by(WorkstationStateHistory.recorded_at.desc()).first()
        decision = db.query(DecisionEvent).filter_by(device_id=device.device_id).order_by(DecisionEvent.recorded_at.desc()).first()
        response.append({
            "device_id": device.device_id,
            "pc_number": device.pc_number,
            "device_name": device.device_name,
            "lab_name": device.lab_name,
            "lab_id": device.lab_id,
            "last_seen_at": device.last_seen_at,
            "state": decision.state if decision else "UNKNOWN",
            "telemetry": DeviceTelemetryResponse.model_validate(telemetry) if telemetry else None,
            "activity": DeviceActivityResponse(
                event_id=activity.event_id,
                recorded_at=activity.recorded_at,
                idle_seconds=activity.idle_seconds,
            ) if activity else None,
        })
    return response


@app.post("/api/v1/activity", status_code=202)
def receive_activity(payload: ActivityCreate, db: Session = Depends(get_db)) -> dict[str, str]:
    ensure_device(db, payload.device_id)
    if db.query(WorkstationStateHistory).filter_by(event_id=payload.event_id).first() is None:
        db.add(WorkstationStateHistory(**payload.model_dump(), recorded_at=datetime.now(timezone.utc)))
    db.commit()
    return {"status": "accepted"}


@app.post("/api/v1/application-sessions", status_code=202)
def receive_application_session(payload: ApplicationSessionCreate, db: Session = Depends(get_db)) -> dict[str, str]:
    ensure_device(db, payload.device_id)
    values = payload.model_dump()
    values["started_at"] = datetime.fromtimestamp(values["started_at"], timezone.utc)
    if values["ended_at"] is not None:
        values["ended_at"] = datetime.fromtimestamp(values["ended_at"], timezone.utc)
    if db.query(ApplicationUsage).filter_by(event_id=payload.event_id).first() is None:
        db.add(ApplicationUsage(**values))
    db.commit()
    return {"status": "accepted"}


@app.get("/api/v1/devices/{device_id}", response_model=DeviceResponse)
def get_device(device_id: str, db: Session = Depends(get_db), session=Depends(require_session)) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    require_lab_access(session, device.lab_id or device.lab_name, db, "DEVICE", device_id)
    return device
