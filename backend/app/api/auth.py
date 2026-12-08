from datetime import datetime, timedelta, timezone
import logging
import os
import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from ..core.agent_auth import check_agent_token, enforcement_enabled, has_device_credential
from ..core.database import get_db as _core_get_db
from ..models.models import AdminAccessEvent, AdminAccount, AdminLabAssignment, AdminSession, AuthFailureRecord, AuthorizationAuditEvent, Device, Lab
from ..schemas.auth import AdminAccessAttemptCreate, AdminLoginCreate, BrowserLoginCreate
from ..services.auth import AuthService
from ..services.connection_manager import manager

router = APIRouter(prefix="/api/v1")
auth_service = AuthService()
failures: dict[str, list[float]] = {}
auth_logger = logging.getLogger("backend.auth")
DASHBOARD_IDENTITY = "WEB_DASHBOARD"
BROWSER_DEVICE_ID = DASHBOARD_IDENTITY
_DUMMY_SCRYPT_HASH = "scrypt$16384$8$1$00000000000000000000000000000000$00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _access_attempt_ttl_seconds() -> int:
    try:
        ttl = int(os.getenv("SMARTLAB_ACCESS_ATTEMPT_TTL_SECONDS", "300"))
    except ValueError:
        ttl = 300
    return max(1, ttl)


def _max_ip_failures() -> int:
    try:
        limit = int(os.getenv("SMARTLAB_MAX_IP_LOGIN_FAILURES", str(auth_service.max_ip_failures)))
    except ValueError:
        limit = auth_service.max_ip_failures
    return max(1, limit)


def _extract_client_ip(request: Request | None) -> str:
    if request is None or request.client is None or not request.client.host:
        return "unknown"
    return str(request.client.host).strip()[:64] or "unknown"


def get_db():
    yield from _core_get_db()


def require_session(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> AdminSession:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    session = auth_service.get_session(db, token)
    if session is None or auth_service.validate_session_account(db, session) is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return session


def require_roles(*roles: str):
    def dependency(session: AdminSession = Depends(require_session)) -> AdminSession:
        if session.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return session
    return dependency


def require_super_admin(session: AdminSession = Depends(require_session)) -> AdminSession:
    if session.role != "SUPER_ADMIN":
        raise HTTPException(status_code=403, detail="Insufficient role")
    return session


def require_lab_access(session: AdminSession, lab_id: str, db: Session, resource_type: str = "LAB", resource_id: str | None = None) -> AdminSession:
    account = auth_service.validate_session_account(db, session)
    if account is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if account.role == "SUPER_ADMIN":
        return session
    if account.role not in {"LAB_ADMIN", "LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    resolved_lab = db.get(Lab, lab_id) or db.query(Lab).filter_by(name=lab_id).first()
    resolved_lab_id = resolved_lab.lab_id if resolved_lab is not None else lab_id
    assignment = db.query(AdminLabAssignment).filter_by(admin_id=session.admin_id, lab_id=resolved_lab_id, active=True).first()
    if assignment is None:
        if resolved_lab is not None:
            try:
                db.add(AuthorizationAuditEvent(event_id=str(uuid.uuid4()), admin_id=session.admin_id, resource_type=resource_type, resource_id=resource_id or resolved_lab_id, resource_lab_id=resolved_lab_id, result="DENIED"))
                db.commit()
            except Exception as exc:
                db.rollback()
                auth_logger.warning("Failed to persist authorization audit event: %s", exc.__class__.__name__)
        raise HTTPException(status_code=403, detail="Laboratory access denied")
    return session


def device_or_404(db: Session, device_id: str) -> Device:
    device = db.get(Device, device_id)
    if device is None or device.decommissioned_at is not None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


@router.post("/admin/access-attempt")
def create_access_attempt(
    payload: AdminAccessAttemptCreate,
    db: Session = Depends(get_db),
    x_smartlab_agent_token: str | None = Header(default=None),
    x_device_token: str | None = Header(default=None),
) -> dict[str, str]:
    requested_identity = payload.device_id.strip()
    if requested_identity == DASHBOARD_IDENTITY:
        db_device_id: str | None = None
        pc_number = DASHBOARD_IDENTITY
        lab_name = DASHBOARD_IDENTITY
    else:
        device = db.get(Device, requested_identity)
        presented_token = x_smartlab_agent_token or x_device_token
        if presented_token or enforcement_enabled() or (device is not None and bool(getattr(device, "credential_hash", None))):
            check_agent_token(requested_identity, presented_token, db)
        device = device_or_404(db, requested_identity)
        db_device_id = device.device_id
        pc_number = device.pc_number
        lab_name = device.lab_name

    existing = db.get(AdminAccessEvent, payload.event_id)
    if existing is not None:
        existing_identity = existing.client_identity if existing.client_identity != "WORKSTATION" else (existing.device_id or DASHBOARD_IDENTITY)
        if existing_identity != requested_identity:
            raise HTTPException(status_code=409, detail="Access event already exists for another device")
        if existing.status != "PENDING":
            raise HTTPException(status_code=409, detail=f"Access event cannot be reused in state '{existing.status}'")
        now_utc = datetime.now(timezone.utc)
        if now_utc >= _as_utc(existing.attempted_at) + timedelta(seconds=_access_attempt_ttl_seconds()):
            existing.status = "EXPIRED"
            db.commit()
            raise HTTPException(status_code=409, detail="Access event has expired")
        return {"status": "PENDING"}

    db.add(AdminAccessEvent(
        event_id=payload.event_id,
        device_id=db_device_id,
        client_identity=requested_identity,
        pc_number=pc_number,
        lab_name=lab_name,
        attempted_at=datetime.now(timezone.utc),
        status="PENDING",
    ))
    db.commit()
    return {"status": "PENDING"}


@router.post("/admin/access-attempt/{event_id}/cancel")
def cancel_access_attempt(
    event_id: str,
    device_id: str | None = Query(default=None),
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    x_smartlab_agent_token: str | None = Header(default=None),
    x_device_token: str | None = Header(default=None),
) -> dict[str, str]:
    event = db.get(AdminAccessEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Access event not found")
    requested_device_id = device_id or (payload.get("device_id") if isinstance(payload, dict) else None)
    event_identity = event.client_identity if event.client_identity != "WORKSTATION" else (event.device_id or DASHBOARD_IDENTITY)
    if requested_device_id and event_identity != requested_device_id.strip():
        raise HTTPException(status_code=400, detail="Access event does not match device")
    if event.device_id is not None:
        device = db.get(Device, event.device_id)
        presented_token = x_smartlab_agent_token or x_device_token
        if presented_token or enforcement_enabled() or (device is not None and bool(getattr(device, "credential_hash", None))):
            check_agent_token(event.device_id, presented_token, db)
    now_utc = datetime.now(timezone.utc)
    if event.status == "PENDING" and now_utc >= _as_utc(event.attempted_at) + timedelta(seconds=_access_attempt_ttl_seconds()):
        event.status = "EXPIRED"
        db.commit()
        raise HTTPException(status_code=409, detail="Access event has expired")
    if event.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"Cannot cancel access event in state '{event.status}'")
    event.status = "CANCELLED"
    db.commit()
    return {"status": "CANCELLED"}


async def _authorize_login(
    payload: BrowserLoginCreate,
    request: Request,
    db: Session,
    event: AdminAccessEvent | None,
    requested_identity: str,
) -> AdminAccount:
    account = db.query(AdminAccount).filter_by(username=payload.username).first()
    now_utc = datetime.now(timezone.utc)
    now_ts = now_utc.timestamp()
    window_start = now_utc - timedelta(minutes=auth_service.lock_minutes)
    client_ip = _extract_client_ip(request)

    attempts = [stamp for stamp in failures.get(payload.username, []) if stamp > now_ts - auth_service.lock_minutes * 60]
    failures[payload.username] = attempts

    db_user_failures = (
        db.query(AuthFailureRecord)
        .filter(
            AuthFailureRecord.username == payload.username,
            AuthFailureRecord.failed_at > window_start,
            AuthFailureRecord.cleared_at.is_(None),
        )
        .count()
    )
    db_ip_failures = 0
    if client_ip != "unknown":
        db_ip_failures = (
            db.query(AuthFailureRecord)
            .filter(
                AuthFailureRecord.client_ip == client_ip,
                AuthFailureRecord.failed_at > window_start,
                AuthFailureRecord.cleared_at.is_(None),
            )
            .count()
        )

    rate_limited = (
        len(attempts) >= auth_service.max_failures
        or db_user_failures >= auth_service.max_failures
        or (client_ip != "unknown" and db_ip_failures >= _max_ip_failures())
    )
    password_ok = auth_service.verify_password(
        payload.password,
        account.password_hash if account is not None else _DUMMY_SCRYPT_HASH,
    )
    valid = (
        not rate_limited
        and account is not None
        and account.enabled
        and password_ok
    )
    if not valid:
        failures[payload.username].append(now_ts)
        try:
            if event is not None:
                event.status = "FAILED"
                if account is not None:
                    event.admin_id = account.admin_id
            db.add(AuthFailureRecord(
                username=payload.username,
                client_ip=client_ip,
                client_identity=requested_identity,
                failed_at=now_utc,
            ))
            db.commit()
        except Exception as exc:
            db.rollback()
            auth_logger.warning("Failed to persist failed login record: %s", exc.__class__.__name__)

        sec_alert = None
        alert_res = None
        try:
            from ..models.models import Alert
            from ..schemas.alerts import AlertResponse

            event_dev_id = event.device_id if event else None
            device = db.get(Device, event_dev_id) if event_dev_id else None
            resolved_lab_id = device.lab_id if device else None
            resolved_lab_name = device.lab_name if device else (event.lab_name if event else requested_identity)
            if device is not None and resolved_lab_id is None and device.lab_name:
                resolved_lab = db.get(Lab, device.lab_name) or db.query(Lab).filter_by(name=device.lab_name).first()
                if resolved_lab is not None:
                    resolved_lab_id = resolved_lab.lab_id
                    resolved_lab_name = resolved_lab.name
            sec_alert = Alert(
                alert_id=str(uuid.uuid4()),
                device_id=event_dev_id,
                lab_id=resolved_lab_id,
                title="Unauthorized Access Attempt",
                description=f"Unauthorized administrator login attempt with username '{payload.username}' on workstation {(event.pc_number if event else None) or requested_identity}.",
                severity="CRITICAL",
                category="Security",
                status="OPEN",
                source="Security Agent",
                system_decision="ACCESS BLOCKED",
                ai_assessment="Potential unauthorized access or credential brute-forcing event.",
                created_at=now_utc,
            )
            db.add(sec_alert)
            db.commit()
            db.refresh(sec_alert)
            alert_res = AlertResponse(
                alert_id=sec_alert.alert_id,
                device_id=sec_alert.device_id,
                pc_number=device.pc_number if device else (event.pc_number if event else None),
                lab_id=sec_alert.lab_id,
                lab_name=resolved_lab_name,
                title=sec_alert.title,
                description=sec_alert.description,
                severity=sec_alert.severity,
                category=sec_alert.category,
                status=sec_alert.status,
                source=sec_alert.source,
                system_decision=sec_alert.system_decision,
                ai_assessment=sec_alert.ai_assessment,
                created_at=sec_alert.created_at,
            )
        except Exception as exc:
            db.rollback()
            auth_logger.warning("Failed to persist security alert for rejected login: %s", exc.__class__.__name__)

        if sec_alert is not None and alert_res is not None:
            try:
                await manager.broadcast({
                    "type": "alert.created",
                    "timestamp": sec_alert.created_at.isoformat(),
                    "device_id": sec_alert.device_id,
                    "lab_id": sec_alert.lab_id,
                    "data": alert_res.model_dump(mode="json"),
                }, lab_id=sec_alert.lab_id)
            except Exception as exc:
                auth_logger.warning("Failed to broadcast security alert over WebSocket: %s", exc.__class__.__name__)

        raise HTTPException(status_code=401, detail="Invalid administrator credentials")

    return account


def _complete_login(
    db: Session,
    account: AdminAccount,
    event: AdminAccessEvent,
    requested_identity: str,
    response: Response,
) -> dict[str, str]:
    now_utc = datetime.now(timezone.utc)
    failures.pop(account.username, None)
    db.query(AuthFailureRecord).filter(
        AuthFailureRecord.username == account.username,
        AuthFailureRecord.cleared_at.is_(None),
    ).update({"cleared_at": now_utc}, synchronize_session=False)

    session, token = auth_service.create_session(db, account, requested_identity)
    event.status = "AUTHORIZED"
    event.authorization_completed_at = now_utc
    event.admin_id = account.admin_id
    event.role = account.role
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {
        "admin_session_id": session.admin_session_id,
        "admin_id": account.admin_id,
        "device_id": session.client_identity,
        "access_token": token,
        "role": account.role,
        "expires_at": session.expires_at.isoformat(),
    }


@router.post("/auth/admin/login")
async def admin_login(
    payload: AdminLoginCreate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    event = db.get(AdminAccessEvent, payload.event_id)
    if event is None:
        raise HTTPException(status_code=400, detail="Invalid access event")
    requested_identity = payload.device_id.strip()
    event_identity = event.client_identity if event.client_identity != "WORKSTATION" else (event.device_id or DASHBOARD_IDENTITY)
    if event_identity != requested_identity:
        raise HTTPException(status_code=400, detail="Access event does not match device")

    now_utc = datetime.now(timezone.utc)
    if event.status == "PENDING" and now_utc >= _as_utc(event.attempted_at) + timedelta(seconds=_access_attempt_ttl_seconds()):
        event.status = "EXPIRED"
        db.commit()
        raise HTTPException(status_code=400, detail="Access event has expired")
    if event.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"Access event cannot be used in state '{event.status}'")

    account = await _authorize_login(payload, request, db, event, requested_identity)
    return _complete_login(db, account, event, requested_identity, response)


@router.post("/auth/browser/login")
async def browser_login(
    payload: BrowserLoginCreate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    account = await _authorize_login(payload, request, db, None, DASHBOARD_IDENTITY)
    event = AdminAccessEvent(
        event_id=str(uuid.uuid4()),
        device_id=None,
        client_identity=DASHBOARD_IDENTITY,
        pc_number="DASHBOARD",
        lab_name="Administration",
        attempted_at=datetime.now(timezone.utc),
        status="PENDING",
    )
    db.add(event)
    return _complete_login(db, account, event, DASHBOARD_IDENTITY, response)


@router.get("/auth/admin/session")
def browser_session(response: Response, session: AdminSession = Depends(require_session), db: Session = Depends(get_db)) -> dict[str, str]:
    account = db.get(AdminAccount, session.admin_id)
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    response.headers["Cache-Control"] = "no-store"
    return {"admin_id": account.admin_id, "username": account.username, "role": account.role, "expires_at": expires_at.isoformat()}


@router.post("/auth/admin/logout")
async def admin_logout(session: AdminSession = Depends(require_session), db: Session = Depends(get_db)) -> dict[str, str]:
    session.status = "LOGGED_OUT"
    session.ended_at = datetime.now(timezone.utc)
    db.commit()
    await manager.disconnect_session(session.admin_session_id, reason="Session logged out")
    return {"status": "LOGGED_OUT"}


@router.get("/admin/super-admin-check")
def super_admin_check(session: AdminSession = Depends(require_super_admin)) -> dict[str, str]:
    return {"status": "authorized", "role": session.role}


@router.post("/admin/{admin_id}/labs/{lab_id}")
def assign_admin_to_lab(admin_id: str, lab_id: str, db: Session = Depends(get_db), _session: AdminSession = Depends(require_super_admin)) -> dict[str, str]:
    account = db.get(AdminAccount, admin_id)
    lab = db.get(Lab, lab_id)
    if account is None or lab is None:
        raise HTTPException(status_code=404, detail="Administrator or laboratory not found")
    if account.role not in {"LAB_ADMIN", "LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY"}:
        raise HTTPException(
            status_code=400,
            detail="Only lab-scoped administrator, assistant, teacher, or faculty accounts can be assigned to laboratories",
        )
    assignment = db.query(AdminLabAssignment).filter_by(admin_id=admin_id, lab_id=lab_id).first()
    if assignment is not None:
        if assignment.active:
            raise HTTPException(status_code=409, detail="Laboratory assignment already exists")
        assignment.active = True
    else:
        db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=admin_id, lab_id=lab_id, active=True))
    db.commit()
    return {"status": "assigned", "admin_id": admin_id, "lab_id": lab_id}


@router.delete("/admin/{admin_id}/labs/{lab_id}")
def unassign_admin_from_lab(admin_id: str, lab_id: str, db: Session = Depends(get_db), _session: AdminSession = Depends(require_super_admin)) -> dict[str, str]:
    assignment = db.query(AdminLabAssignment).filter_by(admin_id=admin_id, lab_id=lab_id, active=True).first()
    if assignment is None:
        raise HTTPException(status_code=404, detail="Laboratory assignment not found")
    assignment.active = False
    db.commit()
    return {"status": "unassigned", "admin_id": admin_id, "lab_id": lab_id}
