"""Authenticated policy and shutdown coordination for enrolled workstations."""

import os
from typing import Literal
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from ..models.models import (
    DecisionEvent, Device, DeviceSession, Lab, LabSchedule, MonitoringPolicy, RestrictedApplication, ShutdownEvent,
    WorkstationCommand, WorkstationOverride, WorkstationSecurityEvent,
)
from ..schemas.decision import DecisionCreate
from ..schemas.shutdown import ShutdownEventCreate
from ..core.agent_auth import token_matches
from ..services.activity_attribution import attribute_activity
from .auth import get_db
from .browser_visits import active_schedules

router = APIRouter(prefix="/api/v1/agent")
SHUTDOWN_TRANSITIONS = {
    "COUNTDOWN": ("CANDIDATE",),
    "EXECUTING": ("COUNTDOWN",),
    "CANCELLED": ("CANDIDATE", "WARNING", "COUNTDOWN"),
    "COMPLETED": ("EXECUTING",),
    "FAILED": ("EXECUTING",),
}


def split_list(value: str | None) -> list[str]:
    return [item for item in (value or "").split(",") if item]


def db_restricted_apps(db: Session | None, lab_id: str | None) -> set[str]:
    if db is None:
        return set()
    condition = RestrictedApplication.lab_id.is_(None)
    if lab_id:
        condition = or_(condition, RestrictedApplication.lab_id == lab_id)
    rows = db.scalars(
        select(RestrictedApplication.process_name).where(
            RestrictedApplication.enabled.is_(True),
            condition,
        )
    ).all()
    return {str(name).strip().casefold() for name in rows if name and str(name).strip()}


def restricted_apps(
    policy: MonitoringPolicy | None = None,
    db: Session | None = None,
    lab_id: str | None = None,
) -> set[str]:
    configured = {name.strip().casefold() for name in os.getenv("SMARTLAB_RESTRICTED_APPS", "").split(",") if name.strip()}
    resolved_lab = lab_id or (policy.lab_id if policy is not None else None)
    return configured | set(split_list(policy.restricted_applications if policy else "")) | db_restricted_apps(db, resolved_lab)


def device_lab(db: Session, device: Device) -> Lab | None:
    if device.lab_id:
        lab = db.get(Lab, device.lab_id)
        if lab is not None:
            return lab
    if device.lab_name:
        lab = db.get(Lab, device.lab_name)
        if lab is not None:
            return lab
        return db.scalars(select(Lab).where(Lab.name == device.lab_name).limit(1)).first()
    return None


def _resolved_lab_id(db: Session, device: Device) -> str | None:
    lab = device_lab(db, device)
    return lab.lab_id if lab is not None else (device.lab_id or device.lab_name)


def exam_active(db: Session, device: Device) -> bool:
    lab = device_lab(db, device)
    return bool(lab and lab.exam_mode)


def restrictions(
    policy: MonitoringPolicy | None,
    lab: Lab | None,
    db: Session | None = None,
    lab_id: str | None = None,
) -> dict:
    """Policy restrictions merged with RestrictedApplication rules and exam lists."""
    exam = bool(lab and lab.exam_mode)
    resolved_lab = lab.lab_id if lab is not None else (lab_id or (policy.lab_id if policy is not None else None))
    apps = restricted_apps(policy, db=db, lab_id=resolved_lab) | (set(split_list(lab.exam_restricted_applications)) if exam else set())
    domains = set(split_list(policy.restricted_domains if policy else ""))
    if exam:
        domains |= set(split_list(lab.exam_restricted_domains))
    return {
        "applications": sorted(apps),
        "domains": sorted(domains),
        "enforce": exam or bool(policy and policy.enforce_restrictions),
        "exam_mode": exam,
    }


def domain_restricted(domain: str, restricted: list[str]) -> bool:
    domain = domain.casefold().strip(".")
    return any(domain == item or domain.endswith("." + item) for item in restricted)


SECURITY_KINDS = Literal[
    "USER_LOGON", "USER_LOGOFF", "SESSION_LOCK", "SESSION_UNLOCK", "CONCURRENT_LOGON",
    "RESTRICTED_APPLICATION", "RESTRICTED_WEBSITE", "AGENT_TAMPER",
]


class SecurityEventCreate(BaseModel):
    event_id: str = Field(min_length=36, max_length=36)
    kind: SECURITY_KINDS
    process_name: str | None = Field(default=None, max_length=200)
    domain: str | None = Field(default=None, max_length=253)
    windows_user: str | None = Field(default=None, max_length=100)
    action_taken: Literal["NONE", "TERMINATED", "BLOCKED", "TERMINATE_FAILED"] | None = None
    recorded_at: datetime


SESSION_DETAILS = {
    "USER_LOGON": "Windows user signed in",
    "USER_LOGOFF": "Windows user signed out",
    "SESSION_LOCK": "Windows session locked",
    "SESSION_UNLOCK": "Windows session unlocked",
    "CONCURRENT_LOGON": "A different Windows account signed in while another session remained open",
    "AGENT_TAMPER": "The SmartLab agent detected tampering or an unexpected stop",
}
SEVERITY = {
    "USER_LOGON": "INFO", "USER_LOGOFF": "INFO", "SESSION_LOCK": "INFO", "SESSION_UNLOCK": "INFO",
    "CONCURRENT_LOGON": "HIGH", "RESTRICTED_APPLICATION": "WARNING", "RESTRICTED_WEBSITE": "WARNING",
    "AGENT_TAMPER": "HIGH", "CAMERA_BLOCKED": "WARNING", "MULTIPLE_PEOPLE": "HIGH", "SEAT_EMPTY": "HIGH",
    "AFTER_HOURS_PRESENCE": "WARNING",
}


def record_security_event(
    db: Session, device: Device, *, event_id: str, kind: str, recorded_at: datetime,
    detail: str, subject: str | None = None, windows_user: str | None = None, action_taken: str | None = None,
    severity: str | None = None,
) -> str:
    existing = db.get(WorkstationSecurityEvent, event_id)
    if existing:
        if existing.device_id != device.device_id:
            raise HTTPException(409, "Security event belongs to a different workstation.")
        return "already_accepted"
    if recorded_at.tzinfo is None:
        raise HTTPException(422, "The security event timestamp needs a timezone.")
    now = datetime.now(timezone.utc)
    recorded_utc = min(recorded_at.astimezone(timezone.utc), now)
    final = severity or SEVERITY.get(kind, "INFO")
    db.add(WorkstationSecurityEvent(
        event_id=event_id, device_id=device.device_id, kind=kind, detail=detail[:255],
        recorded_at=recorded_utc, severity=final,
        windows_user=windows_user, subject=subject, action_taken=action_taken,
    ))
    attribution_details: dict[str, object] = {"detail": detail[:255]}
    if subject:
        attribution_details["subject"] = subject
        if kind == "RESTRICTED_APPLICATION":
            attribution_details["process_name"] = subject
            attribution_details["application_name"] = subject
        elif kind == "RESTRICTED_WEBSITE":
            attribution_details["domain"] = subject
    if action_taken:
        attribution_details["action_taken"] = action_taken
    attribute_activity(
        db,
        source_type="WORKSTATION_SECURITY_EVENT",
        source_event_id=event_id,
        event_type=kind,
        device=device,
        occurred_at=recorded_utc,
        received_at=now,
        details=attribution_details,
        subject_username=windows_user,
        severity=final,
    )
    db.commit()
    if final == "HIGH":
        from ..core.observability import notify

        notify(f"security:{device.device_id}:{kind}", f"HIGH alert on PC {device.pc_number} ({device.lab_name}): {detail}")
    return "accepted"


def enrolled_device(
    device_id: str,
    db: Session = Depends(get_db),
    x_smartlab_agent_token: str = Header(default=""),
    x_device_token: str = Header(default=""),
) -> Device:
    # Shutdown coordination is always strict, even in development.
    presented = x_smartlab_agent_token or x_device_token
    if not token_matches(device_id, presented, db):
        raise HTTPException(401, "Invalid workstation credential.")
    device = db.get(Device, device_id)
    if device is None or device_id == "WEB_DASHBOARD":
        raise HTTPException(404, "Workstation is not registered.")
    return device


@router.post("/{device_id}/security-events", status_code=202)
def receive_security_event(
    payload: SecurityEventCreate,
    device: Device = Depends(enrolled_device),
    db: Session = Depends(get_db),
):
    resolved_lab_obj = device_lab(db, device)
    lab_id = resolved_lab_obj.lab_id if resolved_lab_obj is not None else (device.lab_id or device.lab_name)
    policy = current_policy(db, lab_id, datetime.now(timezone.utc))
    rules = restrictions(policy, resolved_lab_obj, db=db, lab_id=lab_id)
    subject = None
    severity = None
    if payload.kind == "RESTRICTED_APPLICATION":
        subject = (payload.process_name or "").casefold()
        if subject not in rules["applications"]:
            raise HTTPException(409, "The application does not match the current restrictions.")
        detail = f"Restricted application: {subject}"
    elif payload.kind == "RESTRICTED_WEBSITE":
        subject = (payload.domain or "").casefold()
        if not subject or not domain_restricted(subject, rules["domains"]):
            raise HTTPException(409, "The website does not match the current restrictions.")
        detail = f"Restricted website: {subject}"
    else:
        detail = SESSION_DETAILS[payload.kind]
    if rules["exam_mode"] and payload.kind in {"RESTRICTED_APPLICATION", "RESTRICTED_WEBSITE", "CONCURRENT_LOGON"}:
        severity = "HIGH"
        detail = "During exam - " + detail
    if payload.action_taken and payload.action_taken != "NONE":
        detail += f" ({payload.action_taken.lower().replace('_', ' ')})"
    status = record_security_event(
        db, device, event_id=payload.event_id, kind=payload.kind, recorded_at=payload.recorded_at, detail=detail,
        subject=subject, windows_user=payload.windows_user, action_taken=payload.action_taken, severity=severity,
    )
    return {"status": status}


def current_policy(db: Session, lab: str, now: datetime) -> MonitoringPolicy | None:
    # Multiple concurrent policies are ambiguous and cannot authorize shutdown.
    policies = db.scalars(
        select(MonitoringPolicy).where(
            MonitoringPolicy.lab_id == lab,
            MonitoringPolicy.enabled.is_(True),
            MonitoringPolicy.effective_from <= now,
            or_(MonitoringPolicy.effective_until.is_(None), MonitoringPolicy.effective_until > now),
        ).limit(2)
    ).all()
    return policies[0] if len(policies) == 1 else None


def active_override(device_id: str, now: datetime):
    return select(WorkstationOverride.override_id).where(
        WorkstationOverride.device_id == device_id,
        WorkstationOverride.status == "ACTIVE",
        WorkstationOverride.started_at <= now,
        WorkstationOverride.expires_at > now,
    )


def within_shutdown_window(policy: MonitoringPolicy, now: datetime) -> bool:
    start, end = policy.allowed_shutdown_start, policy.allowed_shutdown_end
    if start is None or end is None:
        return False
    utc_now = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    current = utc_now.time().replace(tzinfo=None)
    start_time = start.replace(tzinfo=None)
    end_time = end.replace(tzinfo=None)
    if start_time <= end_time:
        return start_time <= current < end_time
    return current >= start_time or current < end_time


def owned_active_session(db: Session, device: Device, session_id: str | None) -> DeviceSession:
    session = db.get(DeviceSession, session_id) if session_id else None
    if session is None or session.device_id != device.device_id or session.status != "active":
        raise HTTPException(409, "An active workstation session is required.")
    return session


@router.get("/{device_id}/control")
def control_snapshot(
    response: Response,
    event_id: str | None = None,
    device: Device = Depends(enrolled_device),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    lab_row = device_lab(db, device)
    lab = lab_row.lab_id if lab_row is not None else (device.lab_id or device.lab_name)
    policy = current_policy(db, lab, now)
    event = db.get(ShutdownEvent, event_id) if event_id else None
    schedule_open = (
        active_schedules(now).with_only_columns(LabSchedule.schedule_id).where(LabSchedule.lab_id == lab)
    )
    response.headers["Cache-Control"] = "no-store"
    exam = bool(lab_row and lab_row.exam_mode)
    return {
        "server_time": now.isoformat(),
        # An exam counts as an active class: no workstation may shut down during it.
        "schedule_active": exam or db.scalar(select(schedule_open.exists())),
        "exam_mode": exam,
        "restrictions": restrictions(policy, lab_row, db=db, lab_id=lab),
        "commands": deliver_commands(db, device, now),
        "vision": {"enabled": bool(lab_row and lab_row.vision_enabled), "exam_checks": exam},
        "keep_on": db.scalar(select(active_override(device.device_id, now).exists())),
        "cancelled": bool(event and event.device_id == device.device_id and event.status == "CANCELLED"),
        "policy": {
            "id": policy.policy_id,
            "version": policy.version,
            "idle_threshold_seconds": policy.idle_threshold_seconds,
            "warning_duration_seconds": policy.warning_duration_seconds,
            "minimum_confidence": policy.minimum_confidence,
            "protected_workloads": split_list(policy.protected_workloads),
            "restricted_applications": sorted(restricted_apps(policy, db=db, lab_id=lab)),
            "restricted_domains": split_list(policy.restricted_domains),
            "enforce_restrictions": bool(policy.enforce_restrictions),
            "capture_full_url": bool(getattr(policy, "capture_full_url", True)),
            "privacy_excluded_domains": split_list(getattr(policy, "privacy_excluded_domains", "")),
            "web_retention_days": int(getattr(policy, "web_retention_days", 30) or 30),
            "file_retention_days": int(getattr(policy, "file_retention_days", 30) or 30),
            "shutdown_window_open": within_shutdown_window(policy, now),
        } if policy else None,
    }


def deliver_commands(db: Session, device: Device, now: datetime) -> list[dict]:
    rows = db.scalars(
        select(WorkstationCommand)
        .where(WorkstationCommand.device_id == device.device_id, WorkstationCommand.status.in_(("PENDING", "DELIVERED")))
        .order_by(WorkstationCommand.issued_at)
    ).all()
    commands = []
    for row in rows:
        expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
        if expires <= now:
            row.status = "EXPIRED"
            continue
        if row.status == "PENDING":
            row.status, row.delivered_at = "DELIVERED", now
        commands.append({
            "command_id": row.command_id, "kind": row.kind, "message": row.message,
            "issued_at": row.issued_at.isoformat(), "expires_at": expires.isoformat(),
        })
    if rows:
        db.commit()
    return commands


class CommandResult(BaseModel):
    status: Literal["COMPLETED", "FAILED"]
    result: str | None = Field(default=None, max_length=255)


@router.post("/{device_id}/commands/{command_id}/result", status_code=202)
def command_result(
    command_id: str,
    payload: CommandResult,
    device: Device = Depends(enrolled_device),
    db: Session = Depends(get_db),
):
    row = db.get(WorkstationCommand, command_id)
    if row is None or row.device_id != device.device_id:
        raise HTTPException(404, "Command not found.")
    if row.status in {"COMPLETED", "FAILED"}:
        return {"status": row.status}
    if row.status != "DELIVERED":
        raise HTTPException(409, "The command is not awaiting a result.")
    row.status, row.result, row.completed_at = payload.status, payload.result, datetime.now(timezone.utc)
    db.commit()
    return {"status": row.status}


@router.post("/{device_id}/decisions", status_code=202)
def receive_decision(
    payload: DecisionCreate,
    device: Device = Depends(enrolled_device),
    db: Session = Depends(get_db),
):
    if payload.device_id != device.device_id:
        raise HTTPException(403, "Decision workstation does not match credential.")
    owned_active_session(db, device, payload.device_session_id)
    if db.get(DecisionEvent, payload.event_id) is None:
        db.add(DecisionEvent(**payload.model_dump()))
        db.commit()
    return {"status": "accepted"}


def handle_shutdown_event(
    payload: ShutdownEventCreate,
    device: Device,
    db: Session,
) -> dict[str, str]:
    if payload.device_id != device.device_id:
        raise HTTPException(403, "Shutdown workstation does not match credential.")
    session = owned_active_session(db, device, payload.device_session_id)
    now = datetime.now(timezone.utc)
    event = db.get(ShutdownEvent, payload.event_id)
    if event and (event.device_id != device.device_id or event.device_session_id != session.session_id):
        raise HTTPException(409, "Shutdown attempt belongs to another workstation session.")

    if payload.status == "CANCELLED" and event is not None and event.status == "CANCELLED":
        return {"status": "CANCELLED"}

    lab = _resolved_lab_id(db, device)
    policy = current_policy(db, lab, now) if lab else None
    if payload.status in {"CANDIDATE", "COUNTDOWN", "EXECUTING"}:
        if (
            not policy or policy.policy_id != payload.policy_id or policy.version != payload.policy_version
            or not within_shutdown_window(policy, now)
            or db.scalar(select(active_override(device.device_id, now).exists()))
            or db.scalar(select(active_schedules(now).where(LabSchedule.lab_id == lab).exists()))
            or exam_active(db, device)
        ):
            raise HTTPException(409, "Current lab policy does not permit shutdown.")

    if payload.status == "CANDIDATE" and event is None:
        db.add(ShutdownEvent(
            event_id=payload.event_id, device_id=device.device_id, device_session_id=session.session_id,
            candidate_at=now, created_at=now, status=payload.status, reason=payload.reason,
            policy_id=payload.policy_id, policy_version=payload.policy_version,
        ))
    else:
        previous_states = SHUTDOWN_TRANSITIONS.get(payload.status)
        if event is None or not previous_states:
            raise HTTPException(409, "Invalid shutdown transition.")
        values: dict = {"status": payload.status}
        if payload.status == "COUNTDOWN":
            values.update(warning_started_at=now, countdown_started_at=now)
        elif payload.status == "EXECUTING":
            started = event.countdown_started_at
            if policy is None or started is None or event.policy_id != policy.policy_id or event.policy_version != policy.version:
                raise HTTPException(409, "The shutdown countdown policy changed.")
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if now < started + timedelta(seconds=max(1, policy.warning_duration_seconds)):
                raise HTTPException(409, "The shutdown warning is still active.")
            values["executed_at"] = now
        elif payload.status == "CANCELLED":
            values.update(cancelled_at=now, cancellation_reason=payload.cancellation_reason)
        elif payload.status == "COMPLETED":
            values["completed_at"] = now

        change = update(ShutdownEvent).where(
            ShutdownEvent.event_id == payload.event_id,
            ShutdownEvent.status.in_(previous_states),
        )
        if payload.status == "EXECUTING":
            change = change.where(
                ~active_override(device.device_id, now).exists(),
                ~active_schedules(now).where(LabSchedule.lab_id == lab).exists(),
                ~select(Lab.lab_id).where(Lab.lab_id == lab, Lab.exam_mode.is_(True)).exists(),
            )
        if db.execute(change.values(**values)).rowcount != 1:
            raise HTTPException(409, "The shutdown state changed before it was confirmed.")
    db.commit()
    return {"status": payload.status}


@router.post("/{device_id}/shutdown", status_code=202)
def receive_shutdown(
    payload: ShutdownEventCreate,
    device: Device = Depends(enrolled_device),
    db: Session = Depends(get_db),
):
    return handle_shutdown_event(payload, device, db)
