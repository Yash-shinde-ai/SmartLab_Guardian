import hmac
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..models.models import BrowserVisit, Device, DeviceSession, LabSchedule
from ..schemas.monitoring import ExtensionWebEventCreate
from ..services.activity_monitoring import record_web_activity_event, split_csv_list
from .auth import get_db

router = APIRouter(prefix="/api/v1/browser-visits")
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,}")


def active_schedules(at: datetime):
    local = at.astimezone()
    return select(LabSchedule).where(
        LabSchedule.enabled.is_(True),
        or_(
            LabSchedule.schedule_date == local.date(),
            and_(LabSchedule.schedule_date.is_(None), LabSchedule.weekday == local.weekday()),
        ),
        LabSchedule.start_time <= local.time(),
        LabSchedule.end_time > local.time(),
    )


def sanitized_url(raw_url: str) -> str:
    try:
        url = urlsplit(raw_url)
        hostname = url.hostname
        port = url.port
    except ValueError:
        raise HTTPException(422, "Invalid page URL.") from None
    allowed = {host.strip().lower() for host in os.getenv("SMARTLAB_BROWSER_HOSTS", "").split(",")}
    if url.scheme != "https" or not hostname or hostname not in allowed or url.username or url.password or port:
        raise HTTPException(422, "This website is outside the configured lab collection scope.")
    query = ""
    if hostname in {"youtube.com", "www.youtube.com"} and url.path == "/watch":
        video = parse_qs(url.query).get("v", [""])[0]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
            query = f"v={video}"
    return urlunsplit(("https", hostname, url.path or "/", query, ""))


class BrowserVisitCreate(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=2048)


def browser_device(db: Session, device_id: str, token: str) -> Device:
    try:
        tokens = json.loads(os.getenv("SMARTLAB_BROWSER_TOKENS", "{}"))
        expected = tokens.get(device_id, "")
    except (ValueError, AttributeError):
        raise HTTPException(503, "Browser capture has not been configured.") from None
    if (
        not isinstance(expected, str)
        or not TOKEN_PATTERN.fullmatch(expected)
        or not TOKEN_PATTERN.fullmatch(token)
        or not hmac.compare_digest(expected, token)
    ):
        raise HTTPException(401, "Invalid browser capture credential.")
    device = db.get(Device, device_id)
    if device is None or device.device_id == "WEB_DASHBOARD":
        raise HTTPException(404, "Workstation not registered.")
    if device.decommissioned_at is not None:
        raise HTTPException(403, "Workstation has been decommissioned.")
    return device


def scheduled_device(db: Session, device_id: str, token: str, now: datetime) -> tuple[Device, LabSchedule]:
    device = browser_device(db, device_id, token)
    lab_id = device.lab_id or device.lab_name
    schedules = db.scalars(active_schedules(now).where(LabSchedule.lab_id == lab_id).limit(2)).all()
    if len(schedules) != 1:
        raise HTTPException(409, "Exactly one active schedule is required for this lab.")
    return device, schedules[0]


@router.get("/policy")
def browser_policy(
    device_id: str, response: Response,
    x_smartlab_browser_token: str = Header(default=""), db: Session = Depends(get_db),
) -> dict:
    """Restricted websites for this workstation's lab. Applies whether or not a class is scheduled."""
    from .agent_control import current_policy, device_lab, restrictions

    device = browser_device(db, device_id, x_smartlab_browser_token)
    lab_row = device_lab(db, device)
    policy = current_policy(db, (lab_row.lab_id if lab_row is not None else (device.lab_id or device.lab_name)), datetime.now(timezone.utc))
    rules = restrictions(policy, lab_row, db=db, lab_id=(lab_row.lab_id if lab_row is not None else None))
    response.headers["Cache-Control"] = "no-store"
    return {
        "restricted_domains": rules["domains"],
        "enforce": rules["enforce"],
        "exam_mode": rules["exam_mode"],
        "policy_version": policy.version if policy else None,
        "capture_full_url": bool(getattr(policy, "capture_full_url", True)) if policy else True,
        "privacy_excluded_domains": split_csv_list(getattr(policy, "privacy_excluded_domains", "")) if policy else [],
    }


@router.post("/events", status_code=202)
def record_extension_web_event(
    payload: ExtensionWebEventCreate,
    x_smartlab_browser_token: str = Header(default=""),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    from .agent_control import current_policy, device_lab

    device = browser_device(db, payload.device_id, x_smartlab_browser_token)
    lab_row = device_lab(db, device)
    policy = current_policy(db, (lab_row.lab_id if lab_row is not None else (device.lab_id or device.lab_name)), datetime.now(timezone.utc))
    active_sess = (
        db.query(DeviceSession)
        .filter_by(device_id=device.device_id, ended_at=None)
        .order_by(DeviceSession.started_at.desc())
        .first()
    )
    status = record_web_activity_event(
        db,
        payload,
        device,
        policy=policy,
        lab=lab_row,
        fallback_session_id=active_sess.session_id if active_sess else None,
    )
    return {"status": status}


class ViolationCreate(BaseModel):
    event_id: str = Field(min_length=36, max_length=36)
    device_id: str = Field(min_length=1, max_length=100)
    domain: str = Field(min_length=3, max_length=253)
    blocked: bool = False


@router.post("/violations", status_code=202)
def record_violation(
    payload: ViolationCreate, x_smartlab_browser_token: str = Header(default=""), db: Session = Depends(get_db),
) -> dict:
    from .agent_control import current_policy, device_lab, domain_restricted, record_security_event, restrictions

    device = browser_device(db, payload.device_id, x_smartlab_browser_token)
    now = datetime.now(timezone.utc)
    policy = current_policy(db, device.lab_id or device.lab_name, now)
    domain = payload.domain.casefold().strip(".")
    rules = restrictions(policy, device_lab(db, device))
    if not domain_restricted(domain, rules["domains"]):
        raise HTTPException(409, "The website does not match the current restrictions.")
    action = "BLOCKED" if payload.blocked else "NONE"
    status = record_security_event(
        db, device, event_id=payload.event_id, kind="RESTRICTED_WEBSITE", recorded_at=now,
        detail=("During exam - " if rules["exam_mode"] else "") + f"Restricted website: {domain}"
        + (" (blocked)" if payload.blocked else ""),
        subject=domain, action_taken=action, severity="HIGH" if rules["exam_mode"] else None,
    )
    return {"status": status}


@router.get("/status", status_code=204)
def browser_visit_status(
    device_id: str,
    x_smartlab_browser_token: str = Header(default=""),
    db: Session = Depends(get_db),
) -> Response:
    scheduled_device(db, device_id, x_smartlab_browser_token, datetime.now(timezone.utc))
    return Response(status_code=204)


@router.post("", status_code=204)
def record_visit(
    payload: BrowserVisitCreate,
    x_smartlab_browser_token: str = Header(default=""),
    db: Session = Depends(get_db),
) -> Response:
    now = datetime.now(timezone.utc)
    device, schedule = scheduled_device(db, payload.device_id, x_smartlab_browser_token, now)
    url = sanitized_url(payload.url)
    db.add(BrowserVisit(
        device_id=device.device_id, lab_id=schedule.lab_id, schedule_id=schedule.schedule_id,
        schedule_name=schedule.schedule_name, url=url, recorded_at=now,
    ))
    db.commit()
    return Response(status_code=204)
