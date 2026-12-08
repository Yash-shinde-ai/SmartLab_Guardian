"""Remote Command Center and Exam Mode.

Instructors send a message or a screen lock to one PC, a selection or a whole lab. Every command is stored,
picked up by the agent on its next control poll and reported back, so the dashboard shows what actually
happened on each seat. Exam Mode is a lab-wide switch: it blocks shutdowns, merges the exam restriction lists
into enforcement and escalates violations to HIGH alerts.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.models import AdminAccount, AdminSession, Device, Lab, WorkstationCommand
from ..schemas.decision import PolicyCreate
from .admin_overview import assigned_labs, require_dashboard_role, utc
from .auth import get_db, require_lab_access

router = APIRouter(prefix="/api/v1/admin")
MAX_TARGETS = 200


class CommandCreate(BaseModel):
    kind: Literal["MESSAGE", "LOCK_SCREEN"]
    lab_id: str | None = Field(default=None, max_length=100)
    device_ids: list[str] = Field(default_factory=list, max_length=MAX_TARGETS)
    message: str | None = Field(default=None, max_length=500)
    ttl_minutes: int = Field(default=10, ge=1, le=120)

    @field_validator("message", mode="after")
    @classmethod
    def tidy(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None

    @model_validator(mode="after")
    def target_and_text(self):
        if bool(self.lab_id) == bool(self.device_ids):
            raise ValueError("Choose either a lab or a list of workstations.")
        if self.kind == "MESSAGE" and not self.message:
            raise ValueError("A message needs text.")
        return self


def target_devices(db: Session, payload: CommandCreate, session: AdminSession) -> list[Device]:
    active = select(Device).where(Device.decommissioned_at.is_(None), Device.device_id != "WEB_DASHBOARD")
    if payload.lab_id:
        require_lab_access(session, payload.lab_id, db, "COMMAND")
        devices = db.scalars(active.where(Device.lab_id == payload.lab_id)).all()
    else:
        ids = sorted(set(payload.device_ids))
        devices = db.scalars(active.where(Device.device_id.in_(ids))).all()
        if len(devices) != len(ids):
            raise HTTPException(404, "One or more workstations were not found.")
        for lab in {device.lab_id for device in devices}:
            if lab is None and session.role != "SUPER_ADMIN":
                raise HTTPException(403, "Laboratory access denied")
            if lab is not None:
                require_lab_access(session, lab, db, "COMMAND")
    if not devices:
        raise HTTPException(409, "No active workstations to receive the command.")
    return devices


@router.post("/commands", status_code=201)
def send_command(
    payload: CommandCreate, db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role),
) -> dict:
    devices = target_devices(db, payload, session)
    now = datetime.now(timezone.utc)
    batch_id = str(uuid.uuid4())
    for device in devices:
        db.add(WorkstationCommand(
            command_id=str(uuid.uuid4()), device_id=device.device_id, batch_id=batch_id, kind=payload.kind,
            message=payload.message, issued_by=session.admin_id, issued_at=now,
            expires_at=now + timedelta(minutes=payload.ttl_minutes), status="PENDING",
        ))
    db.commit()
    return {"batch_id": batch_id, "targets": len(devices), "kind": payload.kind}


def scoped_commands(session: AdminSession):
    query = select(WorkstationCommand).join(Device, Device.device_id == WorkstationCommand.device_id)
    if session.role != "SUPER_ADMIN":
        query = query.where(Device.lab_id.in_(assigned_labs(session)))
    return query


@router.get("/commands")
def list_batches(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role),
) -> list[dict]:
    """Newest command batches with per-status counts so the dashboard can show delivery progress."""
    expire_stale(db)
    commands = scoped_commands(session).subquery()
    batches = db.execute(
        select(
            commands.c.batch_id, func.min(commands.c.kind), func.min(commands.c.message),
            func.min(commands.c.issued_by), func.min(commands.c.issued_at), func.min(commands.c.expires_at),
        ).group_by(commands.c.batch_id).order_by(func.min(commands.c.issued_at).desc()).limit(limit)
    ).all()
    ids = [row[0] for row in batches]
    counts: dict[str, dict[str, int]] = {batch: {} for batch in ids}
    for batch, status, total in db.execute(
        select(commands.c.batch_id, commands.c.status, func.count())
        .where(commands.c.batch_id.in_(ids)).group_by(commands.c.batch_id, commands.c.status)
    ):
        counts[batch][status] = total
    devices: dict[str, list[dict]] = {batch: [] for batch in ids}
    for row in db.execute(
        select(commands.c.batch_id, commands.c.device_id, Device.pc_number, commands.c.status, commands.c.result)
        .join(Device, Device.device_id == commands.c.device_id).where(commands.c.batch_id.in_(ids))
        .order_by(Device.pc_number)
    ):
        devices[row[0]].append({"device_id": row[1], "pc_number": row[2], "status": row[3], "result": row[4]})
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    return [
        {
            "batch_id": batch, "kind": kind, "message": message, "issued_by": names.get(issued_by, issued_by),
            "issued_at": utc(issued_at), "expires_at": utc(expires_at), "counts": counts[batch],
            "total": sum(counts[batch].values()), "devices": devices[batch],
        }
        for batch, kind, message, issued_by, issued_at, expires_at in batches
    ]


def expire_stale(db: Session) -> int:
    now = datetime.now(timezone.utc)
    changed = 0
    for row in db.scalars(select(WorkstationCommand).where(WorkstationCommand.status.in_(("PENDING", "DELIVERED")))):
        if utc(row.expires_at) <= now:
            row.status = "EXPIRED"
            changed += 1
    if changed:
        db.commit()
    return changed


class ExamModeChange(BaseModel):
    enabled: bool
    restricted_applications: list[str] = Field(default_factory=list, max_length=100)
    restricted_domains: list[str] = Field(default_factory=list, max_length=200)

    _apps = field_validator("restricted_applications", mode="after")(PolicyCreate.normalize_applications.__func__)
    _domains = field_validator("restricted_domains", mode="after")(PolicyCreate.normalize_domains.__func__)


def exam_state(lab: Lab, names: dict[str, str] | None = None) -> dict:
    return {
        "lab_id": lab.lab_id, "lab_name": lab.name, "exam_mode": bool(lab.exam_mode),
        "started_at": utc(lab.exam_started_at),
        "started_by": (names or {}).get(lab.exam_started_by, lab.exam_started_by) if lab.exam_started_by else None,
        "restricted_applications": [a for a in (lab.exam_restricted_applications or "").split(",") if a],
        "restricted_domains": [d for d in (lab.exam_restricted_domains or "").split(",") if d],
    }


@router.get("/exam-mode")
def exam_overview(db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role)) -> list[dict]:
    query = select(Lab).where(Lab.active.is_(True)).order_by(Lab.name)
    if session.role != "SUPER_ADMIN":
        query = query.where(Lab.lab_id.in_(assigned_labs(session)))
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    return [exam_state(lab, names) for lab in db.scalars(query)]


@router.post("/labs/{lab_id}/exam-mode")
def set_exam_mode(
    lab_id: str, payload: ExamModeChange,
    db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role),
) -> dict:
    if session.role == "FACULTY":
        raise HTTPException(403, "Only lab administrators can switch exam mode.")
    require_lab_access(session, lab_id, db, "EXAM_MODE")
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise HTTPException(404, "Laboratory not found")
    apps, domains = ",".join(payload.restricted_applications), ",".join(payload.restricted_domains)
    if len(apps) > 2000 or len(domains) > 2000:
        raise HTTPException(422, "The exam restriction lists are too long.")
    if payload.enabled:
        if not lab.exam_mode:
            lab.exam_started_at, lab.exam_started_by = datetime.now(timezone.utc), session.admin_id
        lab.exam_mode = True
        lab.exam_restricted_applications, lab.exam_restricted_domains = apps, domains
    else:
        lab.exam_mode = False
        lab.exam_started_at = lab.exam_started_by = None
        lab.exam_restricted_applications = lab.exam_restricted_domains = ""
    db.commit()
    names = dict(db.execute(select(AdminAccount.admin_id, AdminAccount.username)).all())
    return exam_state(lab, names)
