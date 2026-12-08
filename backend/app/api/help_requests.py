"""Raise Hand: students ask for help from their PC and instructors work through a live queue.

A workstation can have at most one open request. Instructors acknowledge ("on my way") and resolve it; the
student's PC sees the status on its next poll. Open requests older than HELP_TTL close themselves so a forgotten
hand never lingers into the next class.
"""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.models import AdminAccount, AdminSession, Device, HelpRequest
from .admin_overview import assigned_labs, require_dashboard_role, utc
from .agent_control import enrolled_device
from .auth import get_db, require_lab_access, require_roles

agent_router = APIRouter(prefix="/api/v1/agent")
admin_router = APIRouter(prefix="/api/v1/admin")
HELP_QUEUE_ROLES = ("SUPER_ADMIN", "LAB_ADMIN", "LAB_ASSISTANT", "FACULTY")
require_help_queue_role = require_roles(*HELP_QUEUE_ROLES)
OPEN = ("OPEN", "ACKNOWLEDGED")
HELP_TTL = timedelta(hours=3)


class HelpCreate(BaseModel):
    windows_user: str | None = Field(default=None, max_length=100)
    message: str | None = Field(default=None, max_length=200)


def close_stale(db: Session, now: datetime) -> None:
    stale = db.scalars(select(HelpRequest).where(HelpRequest.status.in_(OPEN), HelpRequest.created_at < now - HELP_TTL)).all()
    for row in stale:
        row.status, row.resolved_at = "EXPIRED", now
    if stale:
        db.commit()


def open_request(db: Session, device_id: str) -> HelpRequest | None:
    return db.scalars(
        select(HelpRequest).where(HelpRequest.device_id == device_id, HelpRequest.status.in_(OPEN))
        .order_by(HelpRequest.created_at.desc())
    ).first()


def position(db: Session, row: HelpRequest) -> int | None:
    if row.status != "OPEN":
        return None
    device = db.get(Device, row.device_id)
    return db.scalar(
        select(func.count()).select_from(HelpRequest).join(Device, Device.device_id == HelpRequest.device_id)
        .where(HelpRequest.status == "OPEN", HelpRequest.created_at <= row.created_at,
               Device.lab_id.is_(None) if device.lab_id is None else Device.lab_id == device.lab_id)
    )


def agent_view(db: Session, row: HelpRequest | None) -> dict:
    if row is None:
        return {"status": "NONE"}
    return {
        "request_id": row.request_id, "status": row.status, "message": row.message,
        "created_at": utc(row.created_at), "acknowledged_at": utc(row.acknowledged_at),
        "position": position(db, row),
    }


@agent_router.post("/{device_id}/help-requests", status_code=201)
def raise_hand(payload: HelpCreate, device: Device = Depends(enrolled_device), db: Session = Depends(get_db)) -> dict:
    now = datetime.now(timezone.utc)
    close_stale(db, now)
    existing = open_request(db, device.device_id)
    if existing is not None:
        return agent_view(db, existing)
    row = HelpRequest(
        request_id=str(uuid.uuid4()), device_id=device.device_id, windows_user=payload.windows_user,
        message=(payload.message or "").strip() or None, status="OPEN", created_at=now,
    )
    db.add(row)
    db.commit()
    return agent_view(db, row)


@agent_router.get("/{device_id}/help-requests/current")
def hand_status(device: Device = Depends(enrolled_device), db: Session = Depends(get_db)) -> dict:
    close_stale(db, datetime.now(timezone.utc))
    return agent_view(db, open_request(db, device.device_id))


@agent_router.delete("/{device_id}/help-requests/current")
def lower_hand(device: Device = Depends(enrolled_device), db: Session = Depends(get_db)) -> dict:
    row = open_request(db, device.device_id)
    if row is not None:
        row.status, row.resolved_at = "CANCELLED", datetime.now(timezone.utc)
        db.commit()
    return {"status": "NONE"}


def scoped(session: AdminSession):
    query = select(HelpRequest, Device).join(Device, Device.device_id == HelpRequest.device_id)
    if session.role != "SUPER_ADMIN":
        query = query.where(Device.lab_id.in_(assigned_labs(session)))
    return query


def admin_view(
    row: HelpRequest,
    device: Device,
    names: dict[str, str],
    now: datetime,
    redact_username: bool = False,
) -> dict:
    created = utc(row.created_at)
    return {
        "request_id": row.request_id, "device_id": row.device_id, "pc_number": device.pc_number,
        "device_name": device.device_name, "lab_id": device.lab_id or device.lab_name, "lab_name": device.lab_name,
        "windows_user": None if redact_username else row.windows_user, "message": row.message, "status": row.status,
        "created_at": created, "acknowledged_at": utc(row.acknowledged_at),
        "acknowledged_by": names.get(row.acknowledged_by, row.acknowledged_by) if row.acknowledged_by else None,
        "resolved_at": utc(row.resolved_at), "waiting_seconds": int((now - created).total_seconds()),
    }


def help_queue(db: Session, session: AdminSession) -> list[dict]:
    """Open and acknowledged requests, oldest first. Shared with the live overview stream."""
    now = datetime.now(timezone.utc)
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    redact = session.role not in {"SUPER_ADMIN", "LAB_ADMIN"}
    rows = db.execute(
        scoped(session).where(HelpRequest.status.in_(OPEN), HelpRequest.created_at >= now - HELP_TTL)
        .order_by(HelpRequest.created_at)
    ).all()
    return [admin_view(row, device, names, now, redact) for row, device in rows]


@admin_router.get("/help-requests")
def list_requests(
    status: str = Query(default="open", pattern="^(open|all)$"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db), session: AdminSession = Depends(require_help_queue_role),
) -> list[dict]:
    now = datetime.now(timezone.utc)
    close_stale(db, now)
    if status == "open":
        return help_queue(db, session)
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    redact = session.role not in {"SUPER_ADMIN", "LAB_ADMIN"}
    rows = db.execute(scoped(session).order_by(HelpRequest.created_at.desc()).limit(limit)).all()
    return [admin_view(row, device, names, now, redact) for row, device in rows]


def owned_request(db: Session, session: AdminSession, request_id: str) -> tuple[HelpRequest, Device]:
    row = db.get(HelpRequest, request_id)
    if row is None:
        raise HTTPException(404, "Help request not found")
    device = db.get(Device, row.device_id)
    if device.lab_id is None and session.role != "SUPER_ADMIN":
        raise HTTPException(403, "Laboratory access denied")
    if device.lab_id is not None:
        require_lab_access(session, device.lab_id, db, "HELP_REQUEST", request_id)
    return row, device


@admin_router.post("/help-requests/{request_id}/acknowledge")
def acknowledge(request_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_help_queue_role)) -> dict:
    row, device = owned_request(db, session, request_id)
    if row.status != "OPEN":
        raise HTTPException(409, "Only waiting requests can be acknowledged.")
    now = datetime.now(timezone.utc)
    row.status, row.acknowledged_at, row.acknowledged_by = "ACKNOWLEDGED", now, session.admin_id
    db.commit()
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    return admin_view(row, device, names, now, session.role not in {"SUPER_ADMIN", "LAB_ADMIN"})


@admin_router.post("/help-requests/{request_id}/resolve")
def resolve(request_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_help_queue_role)) -> dict:
    row, device = owned_request(db, session, request_id)
    if row.status not in OPEN:
        raise HTTPException(409, "The request is already closed.")
    now = datetime.now(timezone.utc)
    row.status, row.resolved_at = "RESOLVED", now
    if row.acknowledged_by is None:
        row.acknowledged_at, row.acknowledged_by = now, session.admin_id
    db.commit()
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    return admin_view(row, device, names, now, session.role not in {"SUPER_ADMIN", "LAB_ADMIN"})
