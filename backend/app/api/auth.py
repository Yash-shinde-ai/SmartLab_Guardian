from datetime import datetime, timezone
import secrets
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.agent_auth import check_agent_token
from ..core.database import SessionLocal
from ..models.models import AdminAccessEvent, AdminAccount, AdminLabAssignment, AdminSession, AuthorizationAuditEvent, Device
from ..schemas.auth import AdminAccessAttemptCreate, AdminLoginCreate, BrowserLoginCreate
from ..services.auth import AuthService

router = APIRouter(prefix="/api/v1")
auth_service = AuthService()
failures: dict[str, list[float]] = {}
BROWSER_DEVICE_ID = "WEB_DASHBOARD"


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
def create_access_attempt(
    payload: AdminAccessAttemptCreate, db: Session = Depends(get_db),
    x_smartlab_agent_token: str | None = Header(default=None),
) -> dict[str, str]:
    check_agent_token(payload.device_id, x_smartlab_agent_token, db)
    device = device_or_404(db, payload.device_id)
    if db.get(AdminAccessEvent, payload.event_id) is not None:
        return {"status": "PENDING"}
    db.add(AdminAccessEvent(event_id=payload.event_id, device_id=device.device_id, pc_number=device.pc_number, lab_name=device.lab_name, attempted_at=datetime.now(timezone.utc), status="PENDING"))
    db.commit()
    return {"status": "PENDING"}


@router.post("/admin/access-attempt/{event_id}/cancel")
def cancel_access_attempt(
    event_id: str, db: Session = Depends(get_db), x_smartlab_agent_token: str | None = Header(default=None),
) -> dict[str, str]:
    event = db.get(AdminAccessEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Access event not found")
    check_agent_token(event.device_id, x_smartlab_agent_token, db)
    if event.status != "PENDING":
        raise HTTPException(status_code=409, detail="Access attempt is no longer pending")
    event.status = "CANCELLED"
    db.commit()
    return {"status": "CANCELLED"}


def authorize_login(payload: BrowserLoginCreate, db: Session, event: AdminAccessEvent | None) -> AdminAccount:
    account = db.query(AdminAccount).filter_by(username=payload.username).first()
    now = datetime.now(timezone.utc).timestamp()
    attempts = [stamp for stamp in failures.get(payload.username, []) if stamp > now - auth_service.lock_minutes * 60]
    failures[payload.username] = attempts
    valid = account is not None and account.enabled and auth_service.verify_password(payload.password, account.password_hash) and len(attempts) < auth_service.max_failures
    if not valid:
        failures[payload.username].append(now)
        if event and event.status == "PENDING":
            event.status = "FAILED"
            db.commit()
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")
    return account


def complete_login(db: Session, account: AdminAccount, event: AdminAccessEvent, response: Response) -> dict[str, str]:
    session, token = auth_service.create_session(db, account, event.device_id)
    event.status = "AUTHORIZED"
    event.authorization_completed_at = datetime.now(timezone.utc)
    event.admin_id = account.admin_id
    event.role = account.role
    db.commit()
    failures.pop(account.username, None)
    response.headers["Cache-Control"] = "no-store"
    return {"admin_session_id": session.admin_session_id, "access_token": token, "admin_id": account.admin_id, "role": account.role, "expires_at": session.expires_at.isoformat()}


@router.post("/auth/admin/login")
def admin_login(payload: AdminLoginCreate, response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    event = db.get(AdminAccessEvent, payload.event_id)
    if event is None or event.status != "PENDING" or event.device_id != payload.device_id:
        raise HTTPException(status_code=400, detail="Invalid access event")
    account = authorize_login(payload, db, event)
    return complete_login(db, account, event, response)


@router.post("/auth/browser/login")
def browser_login(payload: BrowserLoginCreate, response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    account = authorize_login(payload, db, None)
    if db.get(Device, BROWSER_DEVICE_ID) is None:
        # Sessions require a device id. Use a single server-owned browser identity.
        try:
            with db.begin_nested():
                db.add(Device(device_id=BROWSER_DEVICE_ID, pc_number="DASHBOARD", device_name="Browser dashboard", lab_name="Administration"))
        except IntegrityError:
            if db.get(Device, BROWSER_DEVICE_ID) is None:
                raise
    event = AdminAccessEvent(
        event_id=str(uuid.uuid4()), device_id=BROWSER_DEVICE_ID, pc_number="DASHBOARD",
        lab_name="Administration", attempted_at=datetime.now(timezone.utc), status="PENDING",
    )
    db.add(event)
    return complete_login(db, account, event, response)


@router.get("/auth/admin/session")
def browser_session(response: Response, session: AdminSession = Depends(require_session), db: Session = Depends(get_db)) -> dict[str, str]:
    account = db.get(AdminAccount, session.admin_id)
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    response.headers["Cache-Control"] = "no-store"
    return {"admin_id": account.admin_id, "username": account.username, "role": account.role, "expires_at": expires_at.isoformat()}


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
