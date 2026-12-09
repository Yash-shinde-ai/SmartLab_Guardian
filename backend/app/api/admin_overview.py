import asyncio
import os
from datetime import datetime, timedelta, timezone
from time import monotonic
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased
from starlette.concurrency import run_in_threadpool

from ..core.config import resolve_allowed_origins
from ..core.database import SessionLocal, require_current_schema
from ..models.models import (
    AdminAccessEvent, AdminAccount, AdminLabAssignment, AdminNotificationAcknowledgement, AdminSession,
    AuthorizationAuditEvent, DecisionEvent, Device, Lab, PCTelemetry, ShutdownEvent, WorkstationSecurityEvent,
    WorkstationStateHistory,
)
from ..schemas.shutdown import ShutdownEventResponse
from .auth import BROWSER_DEVICE_ID, auth_service, get_db, require_roles, require_super_admin

router = APIRouter(prefix="/api/v1/admin")
DASHBOARD_ROLES = ("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")
require_dashboard_role = require_roles(*DASHBOARD_ROLES)
STARTED_AT = monotonic()
ONLINE_FOR = timedelta(seconds=30)
EVENT_LIMIT = 100
ALERT_WINDOW = timedelta(minutes=15)
ALERT_SEVERITIES = ("WARNING", "HIGH")


def utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def assigned_labs(session: AdminSession):
    return select(AdminLabAssignment.lab_id).where(
        AdminLabAssignment.admin_id == session.admin_id,
        AdminLabAssignment.active.is_(True),
    )


def scope(query, lab_column, session: AdminSession):
    if session.role != "SUPER_ADMIN":
        return query.where(lab_column.in_(assigned_labs(session)))
    return query


def newest(model, identifier, timestamp, now: datetime):
    current = aliased(model)
    current_id = getattr(current, identifier)
    current_time = getattr(current, timestamp)
    return (
        select(current_id)
        .where(current.device_id == Device.device_id, current_time <= now)
        .order_by(current_time.desc(), current_id.desc())
        .limit(1)
        .correlate(Device)
        .scalar_subquery()
    )


def overview(db: Session, session: AdminSession) -> dict:
    started = monotonic()
    revision = require_current_schema(db)
    now = datetime.now(timezone.utc)
    device_lab = func.coalesce(Device.lab_id, Device.lab_name)
    query = (
        select(Device, PCTelemetry, WorkstationStateHistory, DecisionEvent)
        .select_from(Device)
        .outerjoin(PCTelemetry, PCTelemetry.id == newest(PCTelemetry, "id", "collected_at", now))
        .outerjoin(WorkstationStateHistory, WorkstationStateHistory.id == newest(WorkstationStateHistory, "id", "recorded_at", now))
        .outerjoin(DecisionEvent, DecisionEvent.event_id == newest(DecisionEvent, "event_id", "recorded_at", now))
        .where(Device.device_id != BROWSER_DEVICE_ID, Device.decommissioned_at.is_(None))
        .order_by(Device.lab_name, Device.pc_number, Device.device_id)
    )
    devices = []
    for device, telemetry, activity, decision in db.execute(scope(query, device_lab, session)):
        last_seen = utc(device.last_seen_at)
        online = last_seen is not None and now - ONLINE_FOR <= last_seen <= now
        devices.append({
            "device_id": device.device_id,
            "device_name": device.device_name,
            "pc_number": device.pc_number,
            "lab_id": device.lab_id or device.lab_name,
            "lab_name": device.lab_name,
            "last_seen_at": last_seen,
            "online": online,
            "latest_telemetry": ({
                "collected_at": utc(telemetry.collected_at), "cpu_percent": telemetry.cpu_percent,
                "memory_percent": telemetry.memory_percent, "disk_percent": telemetry.disk_percent,
                "bytes_sent": telemetry.bytes_sent, "bytes_received": telemetry.bytes_received,
                "uptime_seconds": telemetry.uptime_seconds,
            } if telemetry else None),
            "latest_activity": ({
                "idle_seconds": activity.idle_seconds, "recorded_at": utc(activity.recorded_at),
            } if activity else None),
            "latest_decision": ({
                "state": decision.state, "decision": decision.decision, "recorded_at": utc(decision.recorded_at),
            } if decision and online and utc(decision.recorded_at) >= now - timedelta(seconds=360) else None),
        })
    labs = [
        {"lab_id": lab.lab_id, "name": lab.name, "active": lab.active, "exam_mode": bool(lab.exam_mode),
         "exam_started_at": utc(lab.exam_started_at)}
        for lab in db.scalars(scope(select(Lab).order_by(Lab.name), Lab.lab_id, session))
    ]
    online = sum(device["online"] for device in devices)
    alert_query = (
        select(WorkstationSecurityEvent, Device.pc_number, device_lab)
        .join(Device, Device.device_id == WorkstationSecurityEvent.device_id)
        .where(WorkstationSecurityEvent.severity.in_(ALERT_SEVERITIES), WorkstationSecurityEvent.recorded_at >= now - ALERT_WINDOW)
        .order_by(WorkstationSecurityEvent.recorded_at.desc()).limit(20)
    )
    alerts = [
        {"id": f"security:{event.event_id}", "device_id": event.device_id, "pc_number": pc_number, "lab_id": lab_id,
         "kind": event.kind, "severity": event.severity, "detail": event.detail, "recorded_at": utc(event.recorded_at)}
        for event, pc_number, lab_id in db.execute(scope(alert_query, device_lab, session))
    ]
    from .help_requests import help_queue

    return {
        "generated_at": now, "devices": devices, "labs": labs, "alerts": alerts,
        "help_queue": help_queue(db, session),
        "counts": {"registered": len(devices), "online": online, "offline": len(devices) - online},
        "health": {
            "api": "ok", "database": "ok", "schema_revision": revision,
            "response_time_ms": round((monotonic() - started) * 1000, 1),
            "uptime_seconds": int(monotonic() - STARTED_AT),
        },
    }


@router.get("/overview")
def overview_read(response: Response, db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        return overview(db, session)
    except (SQLAlchemyError, RuntimeError) as exc:
        raise HTTPException(503, "Dashboard data is temporarily unavailable") from exc


def origin_allowed(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if origin is None:
        return True  # Non-browser clients still have to authenticate.
    configured = resolve_allowed_origins()
    extra = {value.strip() for value in os.getenv("SMARTLAB_DASHBOARD_ORIGINS", "").split(",") if value.strip()}
    allowed = {*configured, *extra}
    parsed = urlsplit(origin)
    host = websocket.headers.get("host", "")
    return (
        origin in allowed
        or (parsed.scheme in {"http", "https"} and parsed.netloc == host)
        or (
            # Local development: the Vite dashboard talking to a backend on this same machine.
            origin in {"http://localhost:5173", "http://127.0.0.1:5173"}
            and host.rsplit(":", 1)[0] in {"localhost", "127.0.0.1"}
        )
    )


def authenticated_overview(token: str) -> dict:
    with SessionLocal() as db:
        session = auth_service.get_session(db, token)
        if session is None:
            raise HTTPException(401)
        if session.role not in DASHBOARD_ROLES:
            raise HTTPException(403)
        return jsonable_encoder(overview(db, session))


@router.websocket("/overview/ws")
async def overview_socket(websocket: WebSocket) -> None:
    if not origin_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    try:
        try:
            login = await asyncio.wait_for(websocket.receive_json(), timeout=5)
            token = login.get("token") if isinstance(login, dict) else None
            if not isinstance(token, str) or not 1 <= len(token) <= 128:
                await websocket.close(code=4401)
                return
        except (ValueError, TimeoutError):
            await websocket.close(code=4401)
            return
        while True:
            snapshot = await run_in_threadpool(authenticated_overview, token)
            await websocket.send_json(snapshot)
            await asyncio.sleep(2)
    except HTTPException as exc:
        await websocket.close(code=4401 if exc.status_code == 401 else 4403)
    except (SQLAlchemyError, RuntimeError):
        await websocket.close(code=1011)
    except WebSocketDisconnect:
        pass


class CreateUser(BaseModel):
    username: str = Field(min_length=1, max_length=150, pattern=r"\S")
    password: str = Field(min_length=12, max_length=256)
    role: str


class UpdateUser(BaseModel):
    role: str | None = None
    enabled: bool | None = None


USER_ROLES = (*DASHBOARD_ROLES, "LAB_ASSISTANT", "SUBJECT_TEACHER", "STUDENT")


def account_data(account: AdminAccount, labs: list[str]) -> dict:
    return {
        "admin_id": account.admin_id, "username": account.username,
        "role": account.role, "enabled": account.enabled, "lab_ids": labs,
    }


@router.get("/users")
def list_users(db: Session = Depends(get_db), _session: AdminSession = Depends(require_super_admin)) -> list[dict]:
    assignments: dict[str, list[str]] = {}
    for admin_id, lab_id in db.execute(
        select(AdminLabAssignment.admin_id, AdminLabAssignment.lab_id)
        .where(AdminLabAssignment.active.is_(True)).order_by(AdminLabAssignment.lab_id)
    ):
        assignments.setdefault(admin_id, []).append(lab_id)
    return [
        account_data(account, assignments.get(account.admin_id, []))
        for account in db.scalars(select(AdminAccount).order_by(AdminAccount.username))
    ]


@router.post("/users", status_code=201)
def create_user(payload: CreateUser, db: Session = Depends(get_db), _session: AdminSession = Depends(require_super_admin)) -> dict:
    if payload.role not in USER_ROLES:
        raise HTTPException(422, "Unsupported account role")
    try:
        account = auth_service.create_account(db, payload.username.strip(), payload.password, payload.role)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An account already uses that username") from exc
    return account_data(account, [])


@router.patch("/users/{admin_id}")
def update_user(admin_id: str, payload: UpdateUser, db: Session = Depends(get_db), session: AdminSession = Depends(require_super_admin)) -> dict:
    account = db.get(AdminAccount, admin_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    if payload.role is not None and payload.role not in USER_ROLES:
        raise HTTPException(422, "Unsupported account role")
    if admin_id == session.admin_id and (payload.enabled is False or payload.role not in (None, "SUPER_ADMIN")):
        raise HTTPException(409, "Your own super administrator access must remain enabled")
    role = payload.role if payload.role is not None else account.role
    enabled = payload.enabled if payload.enabled is not None else account.enabled
    if (account.role, account.enabled) != (role, enabled):
        account.role, account.enabled = role, enabled
        db.execute(
            update(AdminSession)
            .where(AdminSession.admin_id == admin_id, AdminSession.status == "ACTIVE")
            .values(status="REVOKED", ended_at=datetime.now(timezone.utc))
        )
        db.commit()
    labs = list(db.scalars(select(AdminLabAssignment.lab_id).where(
        AdminLabAssignment.admin_id == admin_id, AdminLabAssignment.active.is_(True),
    ).order_by(AdminLabAssignment.lab_id)))
    return account_data(account, labs)


@router.get("/shutdown-events", response_model=list[ShutdownEventResponse])
def list_shutdown_events(db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role)):
    query = select(ShutdownEvent).join(Device)
    return list(db.scalars(scope(query, func.coalesce(Device.lab_id, Device.lab_name), session)
                           .order_by(ShutdownEvent.created_at.desc(), ShutdownEvent.event_id.desc()).limit(EVENT_LIMIT)))


@router.get("/audit-events")
def audit_events(
    q: str = Query(default="", max_length=100),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_dashboard_role),
) -> dict:
    query = scope(
        select(AuthorizationAuditEvent, AdminAccount.username).join(AdminAccount),
        AuthorizationAuditEvent.resource_lab_id, session,
    )
    if search := q.strip():
        query = query.where(or_(*(
            column.icontains(search, autoescape=True)
            for column in (AdminAccount.username, AuthorizationAuditEvent.resource_type, AuthorizationAuditEvent.resource_id,
                           AuthorizationAuditEvent.resource_lab_id, AuthorizationAuditEvent.result)
        )))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(AuthorizationAuditEvent.recorded_at.desc(), AuthorizationAuditEvent.event_id.desc()).offset(offset).limit(limit))
    return {
        "items": [
            {"event_id": event.event_id, "actor": username, "resource_type": event.resource_type,
             "resource_id": event.resource_id, "lab_id": event.resource_lab_id, "result": event.result,
             "recorded_at": utc(event.recorded_at)}
            for event, username in rows
        ],
        "total": total, "offset": offset, "limit": limit,
    }


def notification_feed(db: Session, session: AdminSession, notification_id: str | None = None) -> list[dict]:
    device_lab = func.coalesce(Device.lab_id, Device.lab_name)
    sources = (
        ("login", AdminAccessEvent, AdminAccessEvent.attempted_at, device_lab,
         select(AdminAccessEvent, device_lab).join(Device).where(AdminAccessEvent.status.in_(("FAILED", "AUTHORIZED", "CANCELLED")))),
        ("authorization", AuthorizationAuditEvent, AuthorizationAuditEvent.recorded_at, AuthorizationAuditEvent.resource_lab_id,
         select(AuthorizationAuditEvent, AuthorizationAuditEvent.resource_lab_id)),
        ("shutdown", ShutdownEvent, ShutdownEvent.created_at, device_lab, select(ShutdownEvent, device_lab).join(Device)),
        ("security", WorkstationSecurityEvent, WorkstationSecurityEvent.recorded_at, device_lab,
         select(WorkstationSecurityEvent, device_lab).join(Device).where(WorkstationSecurityEvent.severity.in_(ALERT_SEVERITIES))),
    )
    items = []
    for kind, model, timestamp, lab_column, query in sources:
        if notification_id is not None:
            prefix, _, event_id = notification_id.partition(":")
            if prefix != kind:
                continue
            query = query.where(model.event_id == event_id)
        query = scope(query, lab_column, session).order_by(timestamp.desc(), model.event_id.desc()).limit(EVENT_LIMIT)
        for event, lab_id in db.execute(query):
            if kind == "login":
                title, description, at = f"Administrator access {event.status.lower()}", event.pc_number, event.attempted_at
            elif kind == "authorization":
                title, description, at = f"Access {event.result.lower()}", event.resource_type, event.recorded_at
            elif kind == "security":
                title, description, at = event.detail, event.device_id, event.recorded_at
            else:
                title, description, at = f"Shutdown {event.status.lower()}", event.reason, event.created_at
            items.append({"id": f"{kind}:{event.event_id}", "kind": kind, "title": title,
                          "description": description, "lab_id": lab_id, "recorded_at": utc(at)})
    items.sort(key=lambda item: (item["recorded_at"], item["id"]), reverse=True)
    items = items[:EVENT_LIMIT]
    if items:
        acknowledged = set(db.scalars(select(AdminNotificationAcknowledgement.notification_id).where(
            AdminNotificationAcknowledgement.admin_id == session.admin_id,
            AdminNotificationAcknowledgement.notification_id.in_([item["id"] for item in items]),
        )))
        for item in items:
            item["acknowledged"] = item["id"] in acknowledged
    return items


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role)) -> list[dict]:
    return notification_feed(db, session)


@router.put("/notifications/{notification_id}/acknowledgement", status_code=204)
def acknowledge(notification_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role)) -> Response:
    if len(notification_id) > 100 or not notification_feed(db, session, notification_id):
        raise HTTPException(404, "Notification not found")
    identity = (session.admin_id, notification_id)
    if db.get(AdminNotificationAcknowledgement, identity) is None:
        try:
            db.add(AdminNotificationAcknowledgement(admin_id=session.admin_id, notification_id=notification_id,
                                                   acknowledged_at=datetime.now(timezone.utc)))
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.get(AdminNotificationAcknowledgement, identity) is None:
                raise
    return Response(status_code=204)


@router.get("/security-events")
def security_events(
    response: Response,
    kind: str = Query(default="", max_length=40),
    severity: str = Query(default="", max_length=16),
    device_id: str = Query(default="", max_length=100),
    q: str = Query(default="", max_length=100),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_dashboard_role),
) -> dict:
    """Login, session and content-violation history for the caller's laboratories."""
    device_lab = func.coalesce(Device.lab_id, Device.lab_name)
    query = scope(
        select(WorkstationSecurityEvent, Device.pc_number, Device.lab_name).join(
            Device, Device.device_id == WorkstationSecurityEvent.device_id),
        device_lab, session,
    )
    redact_usernames = session.role not in {"SUPER_ADMIN", "LAB_ADMIN"}
    if kind:
        query = query.where(WorkstationSecurityEvent.kind == kind)
    if severity:
        query = query.where(WorkstationSecurityEvent.severity == severity)
    if device_id:
        query = query.where(WorkstationSecurityEvent.device_id == device_id)
    if search := q.strip():
        search_columns = (
            WorkstationSecurityEvent.detail,
            WorkstationSecurityEvent.subject,
            Device.pc_number,
        )
        if not redact_usernames:
            search_columns = (*search_columns, WorkstationSecurityEvent.windows_user)
        query = query.where(or_(*(column.icontains(search, autoescape=True) for column in search_columns)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(WorkstationSecurityEvent.recorded_at.desc(), WorkstationSecurityEvent.event_id.desc())
                      .offset(offset).limit(limit))
    response.headers["Cache-Control"] = "no-store"
    return {
        "items": [
            {"event_id": event.event_id, "device_id": event.device_id, "pc_number": pc_number, "lab_name": lab_name,
             "kind": event.kind, "severity": event.severity, "detail": event.detail,
             "windows_user": None if redact_usernames else event.windows_user,
             "subject": event.subject, "action_taken": event.action_taken, "recorded_at": utc(event.recorded_at)}
            for event, pc_number, lab_name in rows
        ],
        "total": total, "offset": offset, "limit": limit,
    }
