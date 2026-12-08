"""Webcam vision: derived seat signals from each PC's camera, never images.

The agent runs a pluggable detector on frames in memory and posts only numbers (is someone at the seat, how many
people, is the camera covered). Vision is opt-in per lab here and per PC in the agent config. Alert rules live on
the server so every lab gets the same behaviour:

* CAMERA_BLOCKED        camera covered or frozen (HIGH during an exam)
* MULTIPLE_PEOPLE       two or more people at one seat during an exam
* SEAT_EMPTY            the seat stayed empty for SMARTLAB_EXAM_ABSENCE_SECONDS during an exam
* AFTER_HOURS_PRESENCE  someone at a PC outside class hours (only with SMARTLAB_AFTER_HOURS_ALERTS=1)
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models.models import AdminSession, Device, Lab, LabSchedule, WorkstationSecurityEvent, WorkstationVisionState
from .admin_overview import assigned_labs, require_dashboard_role, utc
from .agent_control import device_lab, enrolled_device, record_security_event
from .auth import get_db, require_lab_access
from .browser_visits import active_schedules

agent_router = APIRouter(prefix="/api/v1/agent")
admin_router = APIRouter(prefix="/api/v1/admin")
FRESH_FOR = timedelta(seconds=90)


def absence_limit() -> timedelta:
    try:
        return timedelta(seconds=max(30, int(os.getenv("SMARTLAB_EXAM_ABSENCE_SECONDS", "120"))))
    except ValueError:
        return timedelta(seconds=120)


class VisionObservation(BaseModel):
    observed_at: datetime
    camera_status: Literal["ACTIVE", "BLOCKED", "UNAVAILABLE"]
    person_present: bool | None = None
    people_count: int | None = Field(default=None, ge=0, le=20)
    confidence: float | None = Field(default=None, ge=0, le=1)
    model: str | None = Field(default=None, max_length=80)


def alert(db: Session, device: Device, kind: str, detail: str, severity: str, now: datetime) -> None:
    record_security_event(
        db, device, event_id=str(uuid.uuid4()), kind=kind, recorded_at=now, detail=detail, severity=severity,
    )


def alerted_since(db: Session, device: Device, kind: str, since: datetime) -> bool:
    return db.scalar(select(WorkstationSecurityEvent.event_id).where(
        WorkstationSecurityEvent.device_id == device.device_id, WorkstationSecurityEvent.kind == kind,
        WorkstationSecurityEvent.recorded_at >= since,
    ).limit(1)) is not None


@agent_router.post("/{device_id}/vision", status_code=202)
def receive_observation(
    payload: VisionObservation, device: Device = Depends(enrolled_device), db: Session = Depends(get_db),
) -> dict:
    lab = device_lab(db, device)
    if lab is None or not lab.vision_enabled:
        raise HTTPException(409, "Webcam vision is switched off for this lab.")
    if payload.observed_at.tzinfo is None:
        raise HTTPException(422, "The observation timestamp needs a timezone.")
    now = datetime.now(timezone.utc)
    observed = min(payload.observed_at.astimezone(timezone.utc), now)
    exam = bool(lab.exam_mode)
    state = db.get(WorkstationVisionState, device.device_id)
    previous_status = state.camera_status if state else None
    previous_present = state.person_present if state else None
    previous_count = state.people_count if state else None
    if state is None:
        state = WorkstationVisionState(device_id=device.device_id, observed_at=observed, camera_status=payload.camera_status)
        db.add(state)

    present = payload.person_present if payload.camera_status == "ACTIVE" else None
    state.observed_at, state.camera_status = observed, payload.camera_status
    state.person_present, state.people_count = present, payload.people_count if present is not None else None
    state.confidence, state.model = payload.confidence, payload.model
    if present is True and previous_present is not True:
        state.present_since, state.absent_since = observed, None
    elif present is False and previous_present is not False:
        state.absent_since, state.present_since = observed, None
    elif present is None:
        state.present_since = state.absent_since = None
    db.commit()

    seat = f"PC {device.pc_number}"
    if payload.camera_status == "BLOCKED" and previous_status != "BLOCKED":
        alert(db, device, "CAMERA_BLOCKED", f"{seat}: camera is covered or not showing a picture",
              "HIGH" if exam else "WARNING", now)
    if exam and present and (payload.people_count or 0) >= 2 and (previous_count or 0) < 2:
        alert(db, device, "MULTIPLE_PEOPLE", f"During exam - {payload.people_count} people at {seat}", "HIGH", now)
    absent_since = utc(state.absent_since)
    if exam and present is False and absent_since and now - absent_since >= absence_limit() \
            and not alerted_since(db, device, "SEAT_EMPTY", absent_since):
        minutes = int((now - absent_since).total_seconds() // 60)
        alert(db, device, "SEAT_EMPTY", f"During exam - {seat} has been empty for {minutes} min", "HIGH", now)
    if (present and previous_present is not True and not exam
            and os.getenv("SMARTLAB_AFTER_HOURS_ALERTS", "0") == "1"
            and not db.scalar(select(active_schedules(now).where(LabSchedule.lab_id == lab.lab_id).exists()))):
        alert(db, device, "AFTER_HOURS_PRESENCE", f"Someone is at {seat} outside class hours", "WARNING", now)
    return {"status": "accepted"}


def vision_view(state: WorkstationVisionState | None, now: datetime) -> dict | None:
    if state is None:
        return None
    observed = utc(state.observed_at)
    fresh = now - observed <= FRESH_FOR
    return {
        "observed_at": observed, "fresh": fresh, "camera_status": state.camera_status if fresh else "STALE",
        "person_present": state.person_present if fresh else None, "people_count": state.people_count if fresh else None,
        "confidence": state.confidence, "model": state.model,
        "present_since": utc(state.present_since), "absent_since": utc(state.absent_since),
    }


@admin_router.get("/vision")
def vision_overview(db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role)) -> dict:
    now = datetime.now(timezone.utc)
    labs = select(Lab).where(Lab.active.is_(True)).order_by(Lab.name)
    devices = (
        select(Device, WorkstationVisionState)
        .outerjoin(WorkstationVisionState, WorkstationVisionState.device_id == Device.device_id)
        .where(Device.decommissioned_at.is_(None), Device.device_id != "WEB_DASHBOARD", Device.lab_id.is_not(None))
        .order_by(Device.lab_name, Device.pc_number)
    )
    if session.role != "SUPER_ADMIN":
        labs = labs.where(Lab.lab_id.in_(assigned_labs(session)))
        devices = devices.where(Device.lab_id.in_(assigned_labs(session)))
    return {
        "labs": [{"lab_id": lab.lab_id, "name": lab.name, "vision_enabled": bool(lab.vision_enabled),
                  "exam_mode": bool(lab.exam_mode)} for lab in db.scalars(labs)],
        "devices": [{"device_id": device.device_id, "pc_number": device.pc_number, "lab_id": device.lab_id,
                     "lab_name": device.lab_name, "vision": vision_view(state, now)} for device, state in db.execute(devices)],
        "absence_limit_seconds": int(absence_limit().total_seconds()),
    }


class VisionToggle(BaseModel):
    enabled: bool


@admin_router.post("/labs/{lab_id}/vision")
def set_vision(
    lab_id: str, payload: VisionToggle, db: Session = Depends(get_db), session: AdminSession = Depends(require_dashboard_role),
) -> dict:
    if session.role == "FACULTY":
        raise HTTPException(403, "Only lab administrators can switch webcam vision.")
    require_lab_access(session, lab_id, db, "VISION")
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise HTTPException(404, "Laboratory not found")
    lab.vision_enabled = payload.enabled
    if not payload.enabled:
        # Forget the last signals so nothing stale is shown once the cameras are off.
        for state in db.scalars(select(WorkstationVisionState).join(Device).where(Device.lab_id == lab_id)):
            db.delete(state)
    db.commit()
    return {"lab_id": lab_id, "vision_enabled": lab.vision_enabled}
