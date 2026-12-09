import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
import logging
import math
import os
from pathlib import Path
from threading import Lock
from time import monotonic

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .core.agent_auth import check_agent_token, configured_tokens, enforcement_enabled, has_device_credential, hash_token, production as is_production
from .core.config import ALLOWED_ORIGINS
from .core.database import SessionLocal, commit_with_rollback, get_db as _core_get_db, require_current_schema
from .core.freshness import FUTURE_CLOCK_SKEW_SECONDS, TELEMETRY_FRESH_SECONDS
from .core.maintenance import MaintenanceWorker
from .core.observability import configure_logging, notify
from .core.production import enforce as enforce_production
from .services.device_sessions import resolve_device_session_id
from .services.activity_attribution import attribute_activity
from .models.models import (
    ApplicationUsage,
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    AuthorizationAuditEvent,
    DecisionEvent,
    Device,
    DeviceSession,
    Lab,
    LabSchedule,
    MonitoringPolicy,
    PCTelemetry,
    WorkstationOverride,
    WorkstationEnrollment,
    WorkstationStateHistory,
)
from .services.intelligence import (
    WorkstationIntelligenceEngine,
    get_latest_activity,
    is_activity_fresh,
    persist_evaluation,
    select_active_monitoring_policy,
    select_latest_fresh_activity,
)
from .schemas.device_sessions import DeviceSessionCreate, DeviceSessionEnd
from .schemas.schemas import (
    ActivityCreate,
    ApplicationSessionCreate,
    AuditLogResponse,
    DashboardStatsResponse,
    DeviceActivityResponse,
    DeviceDashboardResponse,
    DeviceHeartbeatRequest,
    DeviceHeartbeatResponse,
    DeviceRegister,
    DeviceResponse,
    DeviceRegistrationResponse,
    DeviceTelemetryResponse,
    TelemetryCreate,
)
from .services.device_auth import (
    device_auth_logger,
    issue_token_for_device,
    record_device_auth_audit,
    require_device,
    require_device_for_id,
    validate_device_identity_allowed,
)
from .api.monitoring import router as monitoring_router
from .api.maintenance import router as maintenance_router
from .api.admin_overview import router as admin_overview_router
from .api.agent_control import router as agent_control_router
from .api.assistant import router as assistant_router
from .api.browser_visits import router as browser_visits_router
from .api.auth import require_lab_access, require_roles, require_session, router as auth_router
from .api.device_tokens import authorize_device_registration, router as device_tokens_router
from .api.decision import router as decision_router
from .api.intelligence import router as intelligence_router
from .api.shutdown import router as shutdown_router
from .api.ws import router as ws_router
from .api.analytics import router as analytics_router
from .api.presence_diagnostics import router as presence_diagnostics_router
from .api.alerts import router as alerts_router
from .api.workstation_enrollment import router as workstation_enrollment_router
from .api.security import router as security_router
from .api.activity import router as activity_router
from .api.attendance import router as attendance_router
from .api.command_center import router as command_center_router
from .api.enrollment import router as enrollment_router
from .api.help_requests import admin_router as help_admin_router, agent_router as help_agent_router
from .api.vision import admin_router as vision_admin_router, agent_router as vision_agent_router
from .services.energy_analytics import EnergyAnalyticsService
from .services.connection_manager import manager
from .services.security_retention import configured_retention_days, run_security_event_retention

api_logger = logging.getLogger("backend.api")
logger = logging.getLogger("smartlab.api")
maintenance = MaintenanceWorker()


@asynccontextmanager
async def lifespan(application: FastAPI):
    configure_logging()
    enforce_production()
    maintenance.start()
    retention_days = configured_retention_days()
    task = asyncio.create_task(run_security_event_retention(retention_days))
    application.state.security_event_retention_task = task
    logger.info("SmartLab Guardian API started")
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        maintenance.stop()


app = FastAPI(title="SmartLab Guardian API", version="1.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(ALLOWED_ORIGINS),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Device-Token",
        "X-SmartLab-Agent-Token",
        "X-SmartLab-Browser-Token",
        "X-Enrollment-Key",
    ],
)


@app.middleware("http")
async def guard_responses(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        notify(f"error:{request.url.path}", f"Server error on {request.method} {request.url.path}. See backend.log.")
        raise
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    errors = exc.errors()
    safe_errors = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg"), "type": err.get("type")}
        for err in errors
    ]
    api_logger.warning("Validation error on %s %s: %s", request.method, request.url.path, safe_errors)
    return JSONResponse(status_code=422, content={"detail": safe_errors})


app.include_router(monitoring_router)
app.include_router(maintenance_router)
app.include_router(admin_overview_router)
app.include_router(agent_control_router)
app.include_router(assistant_router)
app.include_router(browser_visits_router)
app.include_router(auth_router)
app.include_router(decision_router)
app.include_router(intelligence_router)
app.include_router(shutdown_router)
app.include_router(ws_router)
app.include_router(analytics_router)
app.include_router(presence_diagnostics_router)
app.include_router(alerts_router)
app.include_router(device_tokens_router)
app.include_router(workstation_enrollment_router)
app.include_router(security_router)
app.include_router(activity_router)
app.include_router(attendance_router)
app.include_router(command_center_router)
app.include_router(enrollment_router)
app.include_router(help_admin_router)
app.include_router(help_agent_router)
app.include_router(vision_admin_router)
app.include_router(vision_agent_router)


def get_db():
    yield from _core_get_db()


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        require_current_schema(db)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ok"}


@app.get("/api/v1/labs")
def list_labs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY")),
) -> list[dict[str, object]]:
    query = db.query(Lab).filter(Lab.active.is_(True))
    if session.role != "SUPER_ADMIN":
        assigned_lab_ids = select(AdminLabAssignment.lab_id).where(
            AdminLabAssignment.admin_id == session.admin_id,
            AdminLabAssignment.active.is_(True),
        )
        query = query.filter(Lab.lab_id.in_(assigned_lab_ids))

    now_utc = datetime.now(timezone.utc)
    labs: list[dict[str, object]] = []
    for lab in query.order_by(Lab.name).offset(offset).limit(limit).all():
        devices = db.query(Device).filter(
            Device.lab_id == lab.lab_id,
            Device.decommissioned_at.is_(None),
        ).all()
        labs.append({
            "lab_id": lab.lab_id,
            "name": lab.name,
            "description": lab.description,
            "total_devices": len(devices),
            "online_devices": sum(1 for device in devices if is_device_online(device, now_utc)),
        })
    return labs


@app.post("/api/v1/devices/register", response_model=DeviceRegistrationResponse)
async def register_device(
    payload: DeviceRegister,
    x_device_token: str | None = Header(default=None, alias="X-Device-Token"),
    x_smartlab_agent_token: str | None = Header(default=None, alias="X-SmartLab-Agent-Token"),
    x_enrollment_key: str | None = Header(default=None, alias="X-Enrollment-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(_core_get_db),
) -> dict[str, object]:
    validate_device_identity_allowed(payload.device_id)
    device = db.get(Device, payload.device_id)
    if device is not None and device.decommissioned_at is not None:
        if x_smartlab_agent_token is not None:
            raise HTTPException(status_code=403, detail="This workstation has been decommissioned.")
        raise HTTPException(status_code=410, detail="Workstation has been decommissioned")

    agent_tokens_map = configured_tokens()
    uses_agent_token_flow = bool(
        x_smartlab_agent_token is not None
        or agent_tokens_map
        or has_device_credential(device)
    )
    existing_lab = db.get(Lab, payload.lab_name) or db.query(Lab).filter_by(name=payload.lab_name).first()
    admin_session = None
    if uses_agent_token_flow and not x_enrollment_key and not x_device_token and not authorization:
        check_agent_token(payload.device_id, x_smartlab_agent_token, db)
        if has_device_credential(device):
            device.agent_version = payload.agent_version or device.agent_version
            device.last_seen_at = datetime.now(timezone.utc)
            commit_with_rollback(db)
            db.refresh(device)
            intel = evaluate_device_intelligence(db, device)
            await manager.broadcast({
                "type": "device.online",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "device_id": device.device_id,
                "lab_id": device.lab_id,
                "data": {
                    "device_id": device.device_id,
                    "pc_number": device.pc_number,
                    "device_name": device.device_name,
                    "hostname": device.hostname,
                    "details": device.details,
                    "lab_name": device.lab_name,
                    "lab_id": device.lab_id,
                    "agent_version": device.agent_version,
                    "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
                    "state": intel.state,
                    "intelligence": intel.as_dict(),
                },
            }, lab_id=device.lab_id)
            return {
                "device_id": device.device_id,
                "pc_number": device.pc_number,
                "device_name": device.device_name,
                "hostname": device.hostname,
                "details": device.details,
                "lab_name": device.lab_name,
                "lab_id": device.lab_id,
                "agent_version": device.agent_version,
                "last_seen_at": device.last_seen_at,
                "device_token": None,
                "token_issued": False,
            }
    elif not x_enrollment_key and not x_device_token and not authorization and is_production():
        raise HTTPException(status_code=401, detail="Invalid workstation credential.")
    else:
        admin_session = authorize_device_registration(
            db,
            device,
            payload.device_id,
            existing_lab,
            x_device_token=x_device_token,
            x_enrollment_key=x_enrollment_key,
            authorization=authorization,
        )

    enrollment = db.get(WorkstationEnrollment, payload.device_id)
    if enrollment is not None and device is not None and not has_device_credential(device):
        raise HTTPException(
            status_code=409,
            detail="Use the administrator-issued workstation enrollment code",
        )

    raw_device_token: str | None = None
    token_issued = False

    lab = existing_lab
    if lab is None:
        if device is not None and enrollment is not None and x_device_token is not None:
            lab = db.get(Lab, device.lab_id) if device.lab_id is not None else None
            if lab is None:
                raise HTTPException(status_code=409, detail="Workstation laboratory is unavailable")
        else:
            lab = Lab(lab_id=payload.lab_name, name=payload.lab_name)
            db.add(lab)
            db.flush()
    if device is None:
        device = Device(**payload.model_dump(), hostname=payload.device_name, lab_id=lab.lab_id)
        db.add(device)
    elif enrollment is None or x_device_token is None:
        for key, value in payload.model_dump().items():
            setattr(device, key, value)
        device.hostname = payload.device_name
        device.lab_id = lab.lab_id
    elif device.hostname is None:
        device.hostname = payload.device_name
    # Prevent an authenticated Agent from overwriting dashboard-managed workstation metadata.

    if not has_device_credential(device) and not uses_agent_token_flow:
        raw_device_token, _ = issue_token_for_device(device)
        token_issued = True
        if admin_session is not None:
            record_device_auth_audit(
                db,
                admin_session.admin_id,
                "DEVICE_ENROLLMENT",
                device.device_id,
                lab.lab_id,
                "ALLOWED",
            )
        device_auth_logger.info(
            "Device enrolled with token hash prefix %s",
            (device.device_token_hash or "")[:8],
            extra={
                "device_id": device.device_id,
                "lab_id": lab.lab_id,
                "auth_method": "admin_session" if admin_session is not None else "enrollment_key",
                "token_hash_prefix": (device.device_token_hash or "")[:8],
            },
        )

    device.last_seen_at = datetime.now(timezone.utc)
    commit_with_rollback(db)
    db.refresh(device)

    # Broadcast device.online event
    intel = evaluate_device_intelligence(db, device)
    await manager.broadcast({
        "type": "device.online",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "device_id": device.device_id,
        "lab_id": device.lab_id,
        "data": {
            "device_id": device.device_id,
            "pc_number": device.pc_number,
            "device_name": device.device_name,
            "hostname": device.hostname,
            "details": device.details,
            "lab_name": device.lab_name,
            "lab_id": device.lab_id,
            "agent_version": device.agent_version,
            "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
            "state": intel.state,
            "intelligence": intel.as_dict(),
        }
    }, lab_id=device.lab_id)

    return {
        "device_id": device.device_id,
        "pc_number": device.pc_number,
        "device_name": device.device_name,
        "hostname": device.hostname,
        "details": device.details,
        "lab_name": device.lab_name,
        "lab_id": device.lab_id,
        "agent_version": device.agent_version,
        "last_seen_at": device.last_seen_at,
        "device_token": raw_device_token,
        "token_issued": token_issued,
    }


HEARTBEAT_TIMEOUT_SECONDS = float(os.getenv("SMARTLAB_HEARTBEAT_TIMEOUT", "30.0"))


def is_device_online(device: Device, now_utc: datetime | None = None) -> bool:
    last_seen = _as_utc_dt(device.last_seen_at)
    if last_seen is None:
        return False
    ref_time = _as_utc_dt(now_utc) or datetime.now(timezone.utc)
    return (ref_time - last_seen).total_seconds() <= HEARTBEAT_TIMEOUT_SECONDS


@app.post("/api/v1/devices/{device_id}/heartbeat", response_model=DeviceHeartbeatResponse)
async def receive_heartbeat(
    device_id: str,
    payload: DeviceHeartbeatRequest,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(_core_get_db),
) -> dict[str, object]:
    receipt_time = datetime.now(timezone.utc)
    require_device_for_id(authenticated_device, device_id)
    device = authenticated_device
    device.last_seen_at = receipt_time

    commit_with_rollback(db)
    db.refresh(device)

    # Evaluate intelligence based on live heartbeat
    telemetry = db.query(PCTelemetry).filter_by(device_id=device.device_id).order_by(PCTelemetry.collected_at.desc()).first()
    activity = select_latest_fresh_activity(db, device.device_id, receipt_time) or get_latest_activity(db, device.device_id)
    intel = evaluate_device_intelligence(db, device, telemetry, activity)
    effective_state = intel.state
    if effective_state in {"UNKNOWN", "OFFLINE"}:
        effective_state = "ACTIVE"

    persist_evaluation(db, device.device_id, intel)

    # Broadcast device.online and state.changed to connected WebSocket clients
    await manager.broadcast({
        "type": "device.online",
        "timestamp": receipt_time.isoformat(),
        "device_id": device.device_id,
        "lab_id": device.lab_id,
        "data": {
            "device_id": device.device_id,
            "pc_number": device.pc_number,
            "device_name": device.device_name,
            "lab_name": device.lab_name,
            "lab_id": device.lab_id,
            "last_seen_at": receipt_time.isoformat(),
            "state": effective_state,
            "intelligence": intel.as_dict(),
        }
    }, lab_id=device.lab_id)

    await manager.broadcast({
        "type": "state.changed",
        "timestamp": receipt_time.isoformat(),
        "device_id": device.device_id,
        "lab_id": device.lab_id,
        "data": {
            "device_id": device.device_id,
            "state": effective_state,
            "decision": intel.decision,
            "reason": intel.reason,
            "explanation": intel.explanation,
            "intelligence": intel.as_dict(),
            "last_seen_at": receipt_time.isoformat(),
        }
    }, lab_id=device.lab_id)

    return {
        "device_id": device.device_id,
        "status": "active",
        "last_seen_at": receipt_time,
        "state": effective_state,
        "intelligence": intel.as_dict(),
    }


def _as_utc_dt(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


LEGACY_ACTIVITY_WARNING_INTERVAL_SECONDS = 300.0
legacy_activity_missing_recorded_at_total = 0
_legacy_activity_warning_last_logged: dict[str, float] = {}
_legacy_activity_warning_lock = Lock()


def _record_legacy_activity_without_timestamp(device_id: str, event_id: str) -> None:
    global legacy_activity_missing_recorded_at_total
    with _legacy_activity_warning_lock:
        legacy_activity_missing_recorded_at_total += 1
        now_monotonic = monotonic()
        last_logged = _legacy_activity_warning_last_logged.get(device_id)
        should_log = (
            last_logged is None
            or now_monotonic - last_logged >= LEGACY_ACTIVITY_WARNING_INTERVAL_SECONDS
        )
        if should_log:
            _legacy_activity_warning_last_logged[device_id] = now_monotonic

    if should_log:
        api_logger.warning(
            "Legacy activity received without recorded_at; storing as not fresh",
            extra={"device_id": device_id, "event_id": event_id, "event_type": "activity"},
        )


def ensure_device(db: Session, device_id: str, *, update_last_seen: bool = True) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device is not registered")
    if update_last_seen:
        device.last_seen_at = datetime.now(timezone.utc)
    return device


@app.post("/api/v1/device-sessions")
def start_device_session(
    payload: DeviceSessionCreate,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(_core_get_db),
) -> dict[str, int | str]:
    require_device_for_id(authenticated_device, payload.device_id)
    ensure_device(db, payload.device_id)
    existing = db.get(DeviceSession, payload.session_id)
    if existing is not None:
        return {"session_id": existing.session_id, "status": existing.status}
    session = DeviceSession(session_id=payload.session_id, device_id=payload.device_id, mode=payload.mode, status="active")
    db.add(session)
    commit_with_rollback(db)
    db.refresh(session)
    return {"session_id": session.session_id, "status": session.status}


@app.post("/api/v1/device-sessions/{session_id}/end")
def end_device_session(
    session_id: str,
    payload: DeviceSessionEnd,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(_core_get_db),
) -> dict[str, str]:
    session = db.get(DeviceSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Device session not found")
    require_device_for_id(authenticated_device, session.device_id)
    session.ended_at = datetime.fromtimestamp(payload.ended_at, timezone.utc)
    started_utc = session.started_at.replace(tzinfo=timezone.utc) if session.started_at.tzinfo is None else session.started_at.astimezone(timezone.utc)
    session.duration_seconds = max(0.0, (session.ended_at - started_utc).total_seconds())
    session.status = payload.status
    commit_with_rollback(db)
    return {"status": "updated"}


@app.post("/api/v1/telemetry", status_code=202)
async def receive_telemetry(
    payload: TelemetryCreate,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(_core_get_db),
) -> dict[str, str]:
    require_device_for_id(authenticated_device, payload.device_id)
    device = ensure_device(db, payload.device_id, update_last_seen=False)
    values = payload.model_dump()
    collected_at = datetime.fromtimestamp(values["collected_at"], timezone.utc)
    values["collected_at"] = collected_at

    existing = db.query(PCTelemetry).filter_by(event_id=payload.event_id).first()
    if existing is not None:
        return {"status": "already_accepted"}

    latest_telemetry = (
        db.query(PCTelemetry)
        .filter_by(device_id=device.device_id)
        .order_by(PCTelemetry.collected_at.desc())
        .first()
    )
    latest_collected_at = _as_utc_dt(latest_telemetry.collected_at) if latest_telemetry else None
    is_latest = (latest_collected_at is None) or (collected_at >= latest_collected_at)

    now_utc = datetime.now(timezone.utc)
    age_seconds = (now_utc - collected_at).total_seconds()
    is_fresh = (-FUTURE_CLOCK_SKEW_SECONDS <= age_seconds <= TELEMETRY_FRESH_SECONDS)

    if is_latest and is_fresh:
        device.last_seen_at = now_utc

    telemetry_record = PCTelemetry(**values)
    db.add(telemetry_record)
    commit_with_rollback(db)
    db.refresh(telemetry_record)

    if not (is_latest and is_fresh):
        api_logger.info(
            "Stored historical/out-of-order telemetry %s for %s (collected_at=%s, age=%.1fs) without modifying live status",
            telemetry_record.event_id,
            device.device_id,
            collected_at.isoformat(),
            age_seconds,
        )
        return {"status": "accepted"}

    # Broadcast telemetry.updated event only for fresh, newest telemetry
    await manager.broadcast({
        "type": "telemetry.updated",
        "timestamp": now_utc.isoformat(),
        "device_id": device.device_id,
        "lab_id": device.lab_id,
        "data": {
            "telemetry": DeviceTelemetryResponse.model_validate(telemetry_record).model_dump(mode="json"),
            "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
        }
    }, lab_id=device.lab_id)

    # Re-evaluate workstation intelligence on fresh telemetry update and persist
    intel = evaluate_device_intelligence(db, device, telemetry=telemetry_record)
    persist_evaluation(db, device.device_id, intel)

    # Check resource thresholds and trigger alerts when breached
    if telemetry_record.cpu_percent >= 90.0:
        from .services.alert_service import AlertService
        from .schemas.alerts import AlertCreate
        await AlertService.create_alert(
            db,
            AlertCreate(
                device_id=device.device_id,
                lab_id=device.lab_id,
                title="High CPU Utilization",
                description=f"CPU utilization reached {telemetry_record.cpu_percent:.1f}% on workstation {device.pc_number}.",
                severity="HIGH",
                category="Resource Usage",
                source="PC Agent",
                system_decision="MONITORING",
                ai_assessment="Heavy computational workload detected.",
            ),
            deduplicate_minutes=10,
        )
    elif telemetry_record.memory_percent >= 90.0:
        from .services.alert_service import AlertService
        from .schemas.alerts import AlertCreate
        await AlertService.create_alert(
            db,
            AlertCreate(
                device_id=device.device_id,
                lab_id=device.lab_id,
                title="High Memory Usage",
                description=f"RAM utilization reached {telemetry_record.memory_percent:.1f}% on workstation {device.pc_number}.",
                severity="MEDIUM",
                category="Resource Usage",
                source="Resource Monitor",
                system_decision="MONITORING",
                ai_assessment="Memory pressure from active processes.",
            ),
            deduplicate_minutes=10,
        )

    return {"status": "accepted"}


intelligence_engine = WorkstationIntelligenceEngine()


def evaluate_device_intelligence(db: Session, device: Device, telemetry=None, activity=None):
    now_utc = datetime.now(timezone.utc)
    if telemetry is None:
        telemetry = db.query(PCTelemetry).filter_by(device_id=device.device_id).order_by(PCTelemetry.collected_at.desc()).first()
    if activity is None:
        activity = select_latest_fresh_activity(db, device.device_id, now_utc) or get_latest_activity(db, device.device_id)
    application = db.query(ApplicationUsage).filter_by(device_id=device.device_id).order_by(ApplicationUsage.started_at.desc()).first()
    override = (
        db.query(WorkstationOverride)
        .filter(
            WorkstationOverride.device_id == device.device_id,
            WorkstationOverride.status == "ACTIVE",
            WorkstationOverride.started_at <= now_utc,
            WorkstationOverride.expires_at > now_utc,
        )
        .order_by(WorkstationOverride.expires_at.desc())
        .first()
    )
    policy = select_active_monitoring_policy(db, device, now_utc)
    schedule = db.query(LabSchedule).filter_by(lab_id=device.lab_id, enabled=True).first() if device.lab_id else None

    return intelligence_engine.evaluate(
        device=device,
        telemetry=telemetry,
        activity=activity,
        application=application,
        override=override,
        policy=policy,
        schedule=schedule,
        now=now_utc,
    )


@app.get("/api/v1/devices", response_model=list[DeviceDashboardResponse])
def list_devices(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_session),
) -> list[dict[str, object]]:
    if session.role == "SUPER_ADMIN":
        devices = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
        ).order_by(Device.pc_number).offset(offset).limit(limit).all()
    elif session.role in {"LAB_ADMIN", "LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY"}:
        lab_ids = select(AdminLabAssignment.lab_id).where(AdminLabAssignment.admin_id == session.admin_id, AdminLabAssignment.active.is_(True))
        devices = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
            Device.lab_id.in_(lab_ids),
        ).order_by(Device.pc_number).offset(offset).limit(limit).all()
    else:
        raise HTTPException(status_code=403, detail="Insufficient role")

    now_utc = datetime.now(timezone.utc)
    response: list[dict[str, object]] = []
    for device in devices:
        telemetry = db.query(PCTelemetry).filter_by(device_id=device.device_id).order_by(PCTelemetry.collected_at.desc()).first()
        fresh_activity = select_latest_fresh_activity(db, device.device_id, now_utc)
        latest_activity = get_latest_activity(db, device.device_id)
        activity_for_eval = fresh_activity if fresh_activity is not None else latest_activity
        intel = evaluate_device_intelligence(db, device, telemetry, activity_for_eval)

        last_seen = _as_utc_dt(device.last_seen_at)
        is_recent_heartbeat = is_device_online(device, now_utc)
        effective_state = intel.state
        if is_recent_heartbeat and effective_state in {"UNKNOWN", "OFFLINE"}:
            effective_state = "ACTIVE"
        elif not is_recent_heartbeat:
            effective_state = "OFFLINE"

        if effective_state != "OFFLINE":
            persist_evaluation(db, device.device_id, intel)

        # Distinguish stale telemetry from current telemetry (stale when offline or older than HEARTBEAT_TIMEOUT_SECONDS)
        telemetry_dto = None
        if telemetry:
            col_at = _as_utc_dt(telemetry.collected_at)
            age_sec = (now_utc - col_at).total_seconds()
            is_stale = (effective_state == "OFFLINE") or (age_sec > HEARTBEAT_TIMEOUT_SECONDS)
            telemetry_dto = DeviceTelemetryResponse(
                event_id=telemetry.event_id,
                collected_at=col_at,
                cpu_percent=telemetry.cpu_percent,
                memory_percent=telemetry.memory_percent,
                disk_percent=telemetry.disk_percent,
                bytes_sent=telemetry.bytes_sent,
                bytes_received=telemetry.bytes_received,
                uptime_seconds=telemetry.uptime_seconds,
                is_stale=is_stale,
            )

        display_activity = fresh_activity if fresh_activity is not None else latest_activity
        activity_dto = None
        if display_activity:
            rec_at = _as_utc_dt(display_activity.recorded_at)
            act_is_stale = (effective_state == "OFFLINE") or (not is_activity_fresh(display_activity, now_utc))
            activity_dto = DeviceActivityResponse(
                event_id=display_activity.event_id,
                recorded_at=rec_at,
                idle_seconds=None if effective_state == "OFFLINE" else display_activity.idle_seconds,
                is_stale=act_is_stale,
            )

        response.append({
            "device_id": device.device_id,
            "pc_number": device.pc_number,
            "device_name": device.device_name,
            "hostname": device.hostname,
            "details": device.details,
            "agent_version": device.agent_version,
            "lab_name": device.lab_name,
            "lab_id": device.lab_id,
            "last_seen_at": last_seen,
            "state": effective_state,
            "intelligence": intel.as_dict(),
            "telemetry": telemetry_dto,
            "activity": activity_dto,
        })
    return response


def _validated_activity_timestamp(
    epoch_seconds: float,
    field_name: str,
    now_utc: datetime,
    *,
    max_future_seconds: float = FUTURE_CLOCK_SKEW_SECONDS,
) -> datetime:
    if not math.isfinite(epoch_seconds) or epoch_seconds < 0:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid {field_name}: timestamp must be a finite non-negative epoch",
        )
    if epoch_seconds > now_utc.timestamp() + max_future_seconds:
        raise HTTPException(
            status_code=422,
            detail=f"{field_name} cannot exceed current time by more than {int(max_future_seconds)}s",
        )
    try:
        return datetime.fromtimestamp(epoch_seconds, timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid {field_name} timestamp") from exc


@app.post("/api/v1/activity", status_code=202)
async def receive_activity(
    payload: ActivityCreate,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(_core_get_db),
) -> dict[str, str]:
    require_device_for_id(authenticated_device, payload.device_id)
    device = ensure_device(db, payload.device_id, update_last_seen=False)
    if db.query(WorkstationStateHistory).filter_by(event_id=payload.event_id).first() is not None:
        return {"status": "already_accepted"}

    now_utc = datetime.now(timezone.utc)
    has_explicit_recorded_at = payload.recorded_at is not None
    if has_explicit_recorded_at:
        recorded_at = _validated_activity_timestamp(payload.recorded_at, "recorded_at", now_utc)
    else:
        _record_legacy_activity_without_timestamp(device.device_id, payload.event_id)
        interaction_ts = (
            payload.last_user_interaction
            if payload.last_user_interaction is not None
            else payload.last_interaction
        )
        if interaction_ts is None:
            raise HTTPException(
                status_code=422,
                detail="Activity event must include recorded_at or an interaction timestamp",
            )
        # Legacy events lack recorded_at; derive collection time from interaction + idle_seconds
        # rather than assigning current server time, and never treat them as fresh live activity.
        derived_epoch = interaction_ts + (payload.idle_seconds or 0.0)
        recorded_at = _validated_activity_timestamp(derived_epoch, "derived legacy activity timestamp", now_utc)

    latest_activity = (
        db.query(WorkstationStateHistory)
        .filter_by(device_id=device.device_id)
        .order_by(WorkstationStateHistory.recorded_at.desc(), WorkstationStateHistory.id.desc())
        .first()
    )
    latest_recorded_at = _as_utc_dt(latest_activity.recorded_at) if latest_activity else None
    is_latest = (latest_recorded_at is None) or (recorded_at >= latest_recorded_at)
    age_seconds = (now_utc - recorded_at).total_seconds()
    is_fresh = (
        has_explicit_recorded_at
        and not payload.replayed
        and is_latest
        and -FUTURE_CLOCK_SKEW_SECONDS <= age_seconds <= TELEMETRY_FRESH_SECONDS
    )

    if is_latest and is_fresh:
        device.last_seen_at = now_utc

    values = payload.model_dump(exclude={"recorded_at", "replayed"})
    activity_record = WorkstationStateHistory(
        **values,
        recorded_at=recorded_at,
        is_fresh=is_fresh,
    )
    db.add(activity_record)
    commit_with_rollback(db)
    db.refresh(activity_record)

    if is_latest and is_fresh:
        await manager.broadcast({
            "type": "activity.updated",
            "timestamp": now_utc.isoformat(),
            "device_id": device.device_id,
            "lab_id": device.lab_id,
            "data": {
                "activity": {
                    "event_id": activity_record.event_id,
                    "recorded_at": activity_record.recorded_at.isoformat(),
                    "idle_seconds": activity_record.idle_seconds,
                },
                "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
            }
        }, lab_id=device.lab_id)

        # Evaluate explainable workstation intelligence
        intel = evaluate_device_intelligence(db, device, activity=activity_record)
        persist_evaluation(db, device.device_id, intel)
        await manager.broadcast({
            "type": "state.changed",
            "timestamp": now_utc.isoformat(),
            "device_id": device.device_id,
            "lab_id": device.lab_id,
            "data": {
                "state": intel.state,
                "decision": intel.decision,
                "reason": intel.reason,
                "explanation": intel.explanation,
                "intelligence": intel.as_dict(),
            }
        }, lab_id=device.lab_id)
    return {"status": "accepted"}


@app.post("/api/v1/application-sessions", status_code=202)
def receive_application_session(
    payload: ApplicationSessionCreate,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(_core_get_db),
) -> dict[str, str]:
    require_device_for_id(authenticated_device, payload.device_id)
    device = ensure_device(db, payload.device_id, update_last_seen=False)
    if db.query(ApplicationUsage).filter_by(event_id=payload.event_id).first() is not None:
        return {"status": "already_accepted"}
    now_utc = datetime.now(timezone.utc)
    ref_epoch = payload.ended_at if payload.ended_at is not None else payload.started_at
    age_seconds = now_utc.timestamp() - ref_epoch
    if -FUTURE_CLOCK_SKEW_SECONDS <= age_seconds <= TELEMETRY_FRESH_SECONDS:
        device.last_seen_at = now_utc
    values = payload.model_dump()
    values["device_session_id"] = resolve_device_session_id(
        db,
        payload.device_id,
        payload.device_session_id,
        allow_inactive=True,
    )
    values["started_at"] = datetime.fromtimestamp(values["started_at"], timezone.utc)
    if values["ended_at"] is not None:
        values["ended_at"] = datetime.fromtimestamp(values["ended_at"], timezone.utc)
    application_record = ApplicationUsage(**values)
    db.add(application_record)
    attribute_activity(
        db,
        source_type="APPLICATION_SESSION",
        source_event_id=application_record.event_id,
        event_type="APPLICATION_SESSION",
        device=device,
        occurred_at=application_record.started_at,
        received_at=now_utc,
        details={
            "process_name": application_record.process_name,
            "application_name": application_record.application_name,
            "duration_seconds": application_record.duration_seconds,
        },
    )
    commit_with_rollback(db)
    return {"status": "accepted"}


@app.get("/api/v1/devices/{device_id}", response_model=DeviceResponse)
def get_device(device_id: str, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))) -> Device:
    device = db.get(Device, device_id)
    if device is None or device.decommissioned_at is not None:
        raise HTTPException(status_code=404, detail="Device not found")
    require_lab_access(session, device.lab_id or device.lab_name, db, "DEVICE", device_id)
    return device


@app.get("/api/v1/dashboard/stats", response_model=DashboardStatsResponse)
def get_dashboard_stats(
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_session),
) -> dict[str, object]:
    """Retrieves aggregated statistics for accessible laboratories and workstations."""
    if session.role == "SUPER_ADMIN":
        lab_query = db.query(Lab).filter(Lab.active.is_(True))
        accessible_labs = lab_query.all()
        accessible_lab_ids = [l.lab_id for l in accessible_labs]
        total_labs = len(accessible_lab_ids)
        device_query = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
        )
    elif session.role in {"LAB_ADMIN", "FACULTY"}:
        assigned_lab_ids_select = select(AdminLabAssignment.lab_id).where(
            AdminLabAssignment.admin_id == session.admin_id,
            AdminLabAssignment.active.is_(True),
        )
        lab_query = db.query(Lab).filter(
            Lab.active.is_(True),
            Lab.lab_id.in_(assigned_lab_ids_select),
        )
        accessible_labs = lab_query.all()
        accessible_lab_ids = [l.lab_id for l in accessible_labs]
        total_labs = len(accessible_lab_ids)
        accessible_lab_names = [l.name for l in accessible_labs]
        device_query = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
            (Device.lab_id.in_(accessible_lab_ids)) | (Device.lab_name.in_(accessible_lab_names)),
        )
    else:
        raise HTTPException(status_code=403, detail="Insufficient role")

    devices = device_query.all()
    total_devices = len(devices)

    now_utc = datetime.now(timezone.utc)
    online_device_ids = [d.device_id for d in devices if is_device_online(d, now_utc)]

    online_count = len(online_device_ids)
    offline_count = max(0, total_devices - online_count)

    idle_count = 0
    active_count = 0
    for dev_id in online_device_ids:
        h = select_latest_fresh_activity(db, dev_id, now_utc)
        if h and h.idle_seconds is not None and h.idle_seconds >= 300.0:
            idle_count += 1
        else:
            active_count += 1

    return {
        "total_labs": total_labs,
        "total_workstations": total_devices,
        "online_workstations": online_count,
        "offline_workstations": offline_count,
        "idle_workstations": idle_count,
        "active_workstations": active_count,
        "energy_saved_kwh": None,
        "energy_savings_usd": None,
        "total_pcs": total_devices,
        "online": online_count,
        "offline": offline_count,
        "idle": idle_count,
        "active": active_count,
    }


@app.get("/api/v1/audit-logs", response_model=list[AuditLogResponse])
def list_audit_logs(
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    lab_id: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_session),
) -> list[dict[str, object]]:
    """Lists audit log events with deterministic ordering, pagination, and role-based laboratory scoping."""
    if session.role == "SUPER_ADMIN":
        query = db.query(AuthorizationAuditEvent)
        if lab_id:
            query = query.filter(AuthorizationAuditEvent.resource_lab_id == lab_id)
    elif session.role in {"LAB_ADMIN", "FACULTY"}:
        assigned_lab_ids = [
            row[0]
            for row in db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .all()
        ]
        if lab_id:
            if lab_id not in assigned_lab_ids:
                raise HTTPException(status_code=403, detail="Laboratory access denied")
            query = db.query(AuthorizationAuditEvent).filter(AuthorizationAuditEvent.resource_lab_id == lab_id)
        else:
            query = db.query(AuthorizationAuditEvent).filter(
                AuthorizationAuditEvent.resource_lab_id.in_(assigned_lab_ids)
            )
    else:
        raise HTTPException(status_code=403, detail="Insufficient role")

    if resource_type:
        query = query.filter(AuthorizationAuditEvent.resource_type == resource_type)

    total_count = query.count()
    response.headers["X-Total-Count"] = str(total_count)

    records = (
        query.order_by(
            AuthorizationAuditEvent.recorded_at.desc(),
            AuthorizationAuditEvent.event_id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    admin_ids = {r.admin_id for r in records if r.admin_id}
    usernames = {}
    if admin_ids:
        admins = (
            db.query(AdminAccount.admin_id, AdminAccount.username)
            .filter(AdminAccount.admin_id.in_(admin_ids))
            .all()
        )
        usernames = {a.admin_id: a.username for a in admins}

    return [
        {
            "event_id": r.event_id,
            "admin_id": r.admin_id,
            "admin_username": usernames.get(r.admin_id),
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "resource_lab_id": r.resource_lab_id,
            "result": r.result,
            "recorded_at": r.recorded_at,
        }
        for r in records
    ]


# --- Dashboard hosting: serve the built React app from the API so one HTTPS origin covers both. ---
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
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
