import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .core.agent_auth import check_agent_token
from .core.maintenance import MaintenanceWorker
from .core.observability import configure_logging, notify
from .core.production import enforce as enforce_production
from .core.database import SessionLocal, require_current_schema
from .models.models import ApplicationUsage, Device, DeviceSession, Lab, PCTelemetry, WorkstationStateHistory
from .schemas.device_sessions import DeviceSessionCreate, DeviceSessionEnd
from .schemas.schemas import (
    ActivityCreate,
    ApplicationSessionCreate,
    DeviceRegister,
    DeviceResponse,
    TelemetryCreate,
)
from .api.monitoring import router as monitoring_router
from .api.admin_overview import router as admin_overview_router
from .api.agent_control import router as agent_control_router
from .api.assistant import router as assistant_router
from .api.browser_visits import router as browser_visits_router
from .api.auth import require_lab_access, require_session, router as auth_router
from .api.decision import router as decision_router
from .api.intelligence import router as intelligence_router
from .api.shutdown import router as shutdown_router
from .api.attendance import router as attendance_router
from .api.command_center import router as command_center_router
from .api.enrollment import router as enrollment_router
from .api.help_requests import admin_router as help_admin_router, agent_router as help_agent_router
from .api.vision import admin_router as vision_admin_router, agent_router as vision_agent_router

logger = logging.getLogger("smartlab.api")
maintenance = MaintenanceWorker()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    enforce_production()
    maintenance.start()
    logger.info("SmartLab Guardian API started")
    try:
        yield
    finally:
        maintenance.stop()


app = FastAPI(title="SmartLab Guardian API", version="1.1.0", lifespan=lifespan)


@app.middleware("http")
async def guard_responses(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        notify(f"error:{request.url.path}", f"Server error on {request.method} {request.url.path}. See backend.log.")
        response = JSONResponse({"detail": "Internal server error"}, status_code=500)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response

app.include_router(admin_overview_router)
app.include_router(agent_control_router)
app.include_router(assistant_router)
app.include_router(monitoring_router)
app.include_router(browser_visits_router)
app.include_router(auth_router)
app.include_router(decision_router)
app.include_router(intelligence_router)
app.include_router(shutdown_router)
app.include_router(attendance_router)
app.include_router(command_center_router)
app.include_router(enrollment_router)
app.include_router(help_admin_router)
app.include_router(help_agent_router)
app.include_router(vision_admin_router)
app.include_router(vision_agent_router)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        require_current_schema(db)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ok"}


@app.post("/api/v1/devices/register", response_model=DeviceResponse)
def register_device(payload: DeviceRegister, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> Device:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
    device = db.get(Device, payload.device_id)
    if device is not None and device.credential_hash:
        # Enrolled PCs keep the seat and lab an administrator assigned; the agent only reports its version.
        device.agent_version = payload.agent_version or device.agent_version
        device.last_seen_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(device)
        return device
    lab = db.get(Lab, payload.lab_name) or db.query(Lab).filter_by(name=payload.lab_name).first()
    if lab is None:
        lab = Lab(lab_id=payload.lab_name, name=payload.lab_name)
        db.add(lab)
        db.flush()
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
def start_device_session(payload: DeviceSessionCreate, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, int | str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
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
def end_device_session(session_id: str, payload: DeviceSessionEnd, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, str]:
    session = db.get(DeviceSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Device session not found")
    check_agent_token(session.device_id, x_smartlab_agent_token, db)
    session.ended_at = datetime.fromtimestamp(payload.ended_at, timezone.utc)
    session.duration_seconds = max(0.0, (session.ended_at - session.started_at.replace(tzinfo=timezone.utc)).total_seconds())
    session.status = payload.status
    db.commit()
    return {"status": "updated"}


@app.post("/api/v1/telemetry", status_code=202)
def receive_telemetry(payload: TelemetryCreate, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
    ensure_device(db, payload.device_id)
    values = payload.model_dump()
    values["collected_at"] = datetime.fromtimestamp(values["collected_at"], timezone.utc)
    existing = db.query(PCTelemetry).filter_by(event_id=payload.event_id).first()
    if existing is not None:
        return {"status": "already_accepted"}
    db.add(PCTelemetry(**values))
    db.commit()
    return {"status": "accepted"}


@app.post("/api/v1/activity", status_code=202)
def receive_activity(payload: ActivityCreate, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
    ensure_device(db, payload.device_id)
    if db.query(WorkstationStateHistory).filter_by(event_id=payload.event_id).first() is None:
        db.add(WorkstationStateHistory(**payload.model_dump(), recorded_at=datetime.now(timezone.utc)))
    db.commit()
    return {"status": "accepted"}


@app.post("/api/v1/application-sessions", status_code=202)
def receive_application_session(payload: ApplicationSessionCreate, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None)) -> dict[str, str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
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


# --- Dashboard hosting (task 35): serve the built React app from the API so one HTTPS origin covers both. ---
DASHBOARD_DIR = Path(os.getenv("SMARTLAB_DASHBOARD_DIR", Path(__file__).resolve().parents[2] / "dashboard" / "dist"))


@app.get("/{path:path}", include_in_schema=False)
def dashboard(path: str):
    if path.startswith(("api/", "health")) or not (DASHBOARD_DIR / "index.html").is_file():
        raise HTTPException(404, "Not found")
    root = DASHBOARD_DIR.resolve()
    candidate = (root / path).resolve()
    if path and candidate.is_file() and candidate.is_relative_to(root):
        cache = "public, max-age=31536000, immutable" if "/assets/" in candidate.as_posix() else "no-cache"
        return FileResponse(candidate, headers={"Cache-Control": cache})
    # Client-side routes (/dashboard, /help-queue, ...) all load the single-page app.
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
