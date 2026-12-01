from datetime import datetime, timezone
import secrets
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.models import AdminAccessEvent, AdminAccount, AdminLabAssignment, AdminSession, AuthorizationAuditEvent, Device
from ..schemas.auth import AdminAccessAttemptCreate, AdminLoginCreate
from ..services.auth import AuthService

router = APIRouter(prefix="/api/v1")
auth_service = AuthService()
failures: dict[str, list[float]] = {}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_session(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> AdminSession:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    session = auth_service.get_session(db, authorization[7:])
    if session is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    account = db.get(AdminAccount, session.admin_id)
    if account is None or not account.enabled:
        if session.status == "ACTIVE":
            session.status = "REVOKED"
            session.ended_at = datetime.now(timezone.utc)
            db.commit()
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
    account = db.get(AdminAccount, session.admin_id)
    if account is None or not account.enabled:
        raise HTTPException(status_code=401, detail="Authentication required")
    if session.role == "SUPER_ADMIN":
        return session
    if session.role not in {"LAB_ADMIN", "FACULTY"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    assignment = db.query(AdminLabAssignment).filter_by(admin_id=session.admin_id, lab_id=lab_id, active=True).first()
    if assignment is None:
        db.add(AuthorizationAuditEvent(event_id=str(uuid.uuid4()), admin_id=session.admin_id, resource_type=resource_type, resource_id=resource_id or lab_id, resource_lab_id=lab_id, result="DENIED"))
        db.commit()
        raise HTTPException(status_code=403, detail="Laboratory access denied")
    return session


def device_or_404(db: Session, device_id: str) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


@router.post("/admin/access-attempt")
def create_access_attempt(payload: AdminAccessAttemptCreate, db: Session = Depends(get_db)) -> dict[str, str]:
    device = device_or_404(db, payload.device_id)
    if db.get(AdminAccessEvent, payload.event_id) is not None:
        return {"status": "PENDING"}
    db.add(AdminAccessEvent(event_id=payload.event_id, device_id=device.device_id, pc_number=device.pc_number, lab_name=device.lab_name, attempted_at=datetime.now(timezone.utc), status="PENDING"))
    db.commit()
    return {"status": "PENDING"}


@router.post("/admin/access-attempt/{event_id}/cancel")
def cancel_access_attempt(event_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    event = db.get(AdminAccessEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Access event not found")
    event.status = "CANCELLED"
    db.commit()
    return {"status": "CANCELLED"}


@router.post("/auth/admin/login")
def admin_login(payload: AdminLoginCreate, db: Session = Depends(get_db)) -> dict[str, str | int]:
    event = db.get(AdminAccessEvent, payload.event_id)
    account = db.query(AdminAccount).filter_by(username=payload.username).first()
    now = datetime.now(timezone.utc).timestamp()
    attempts = [stamp for stamp in failures.get(payload.username, []) if stamp > now - auth_service.lock_minutes * 60]
    failures[payload.username] = attempts
    valid = account is not None and account.enabled and auth_service.verify_password(payload.password, account.password_hash) and len(attempts) < auth_service.max_failures
    if not valid:
        failures[payload.username].append(now)
        if event:
            event.status = "FAILED"
            db.commit()
            try:
                from ..models.models import Alert
                device = db.get(Device, event.device_id) if event.device_id else None
                sec_alert = Alert(
                    alert_id=str(uuid.uuid4()),
                    device_id=event.device_id,
                    lab_id=device.lab_id if device else None,
                    title="Unauthorized Access Attempt",
                    description=f"Unauthorized administrator login attempt with username '{payload.username}' on workstation {event.pc_number or event.device_id}.",
                    severity="CRITICAL",
                    category="Security",
                    status="OPEN",
                    source="Security Agent",
                    system_decision="ACCESS BLOCKED",
                    ai_assessment="Potential unauthorized access or credential brute-forcing event.",
                    created_at=datetime.now(timezone.utc),
                )
                db.add(sec_alert)
                db.commit()
                # Broadcast alert over WebSocket asynchronously
                import asyncio
                from ..services.connection_manager import manager
                from ..schemas.alerts import AlertResponse
                alert_res = AlertResponse(
                    alert_id=sec_alert.alert_id,
                    device_id=sec_alert.device_id,
                    pc_number=device.pc_number if device else event.pc_number,
                    lab_id=sec_alert.lab_id,
                    lab_name=device.lab_name if device else event.lab_name,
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
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(manager.broadcast({
                        "type": "alert.created",
                        "timestamp": sec_alert.created_at.isoformat(),
                        "device_id": sec_alert.device_id,
                        "lab_id": sec_alert.lab_id,
                        "data": alert_res.model_dump(mode="json"),
                    }, lab_id=sec_alert.lab_id))
                except RuntimeError:
                    pass
            except Exception:
                pass
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")
    if event is None or event.device_id != payload.device_id:
        raise HTTPException(status_code=400, detail="Invalid access event")
    session, token = auth_service.create_session(db, account, payload.device_id)
    event.status = "AUTHORIZED"
    event.authorization_completed_at = datetime.now(timezone.utc)
    event.admin_id = account.admin_id
    event.role = account.role
    db.commit()
    return {"admin_session_id": session.admin_session_id, "access_token": token, "role": account.role, "expires_at": session.expires_at.isoformat()}


@router.post("/auth/admin/logout")
def admin_logout(session: AdminSession = Depends(require_session), db: Session = Depends(get_db)) -> dict[str, str]:
    session.status = "LOGGED_OUT"
    session.ended_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "LOGGED_OUT"}


@router.get("/admin/super-admin-check")
def super_admin_check(session: AdminSession = Depends(require_super_admin)) -> dict[str, str]:
    return {"status": "authorized", "role": session.role}


@router.post("/admin/{admin_id}/labs/{lab_id}")
def assign_admin_to_lab(admin_id: str, lab_id: str, db: Session = Depends(get_db), _session: AdminSession = Depends(require_super_admin)) -> dict[str, str]:
    from ..models.models import Lab

    if db.get(AdminAccount, admin_id) is None or db.get(Lab, lab_id) is None:
        raise HTTPException(status_code=404, detail="Administrator or laboratory not found")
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