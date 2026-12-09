from datetime import datetime, timezone

from sqlalchemy.orm import Session, selectinload

from ..models.models import ActivityAttribution, Device, Lab, LabSchedule, LabScheduleContext

UNSCHEDULED = "UNSCHEDULED_LAB_ACTIVITY"
SCHEDULED = "SCHEDULED"


def _canonical_lab_id(db: Session, device: Device) -> str | None:
    if device.lab_id is not None and db.get(Lab, device.lab_id) is not None:
        return device.lab_id
    lab_name = (device.lab_name or "").strip()
    if not lab_name:
        return None
    lab = db.get(Lab, lab_name) or db.query(Lab).filter_by(name=lab_name).first()
    return lab.lab_id if lab is not None else None


def _matches_schedule(
    schedule: LabSchedule,
    context: LabScheduleContext | None,
    device_id: str,
    occurred_at: datetime,
) -> bool:
    local_time = occurred_at.astimezone()
    if schedule.schedule_date is not None:
        if schedule.schedule_date != local_time.date():
            return False
    elif schedule.weekday is not None and schedule.weekday != local_time.weekday():
        return False

    schedule_time = local_time.timetz().replace(tzinfo=None)
    if not schedule.start_time <= schedule_time < schedule.end_time:
        return False

    workstation_ids = context.workstation_ids if context is not None else []
    return not workstation_ids or device_id in workstation_ids


def attribute_activity(
    db: Session,
    *,
    source_type: str,
    source_event_id: str,
    event_type: str,
    device: Device,
    occurred_at: datetime,
    received_at: datetime,
    details: dict[str, object],
    subject_username: str | None = None,
    severity: str | None = None,
    alert_id: str | None = None,
) -> ActivityAttribution:
    if source_type not in {"APPLICATION_SESSION", "SECURITY_EVENT", "WORKSTATION_SECURITY_EVENT"}:
        raise ValueError("Unsupported activity attribution source")

    existing = (
        db.query(ActivityAttribution)
        .filter_by(source_type=source_type, source_event_id=source_event_id)
        .first()
    )
    if existing is not None:
        return existing

    occurred_utc = (
        occurred_at.replace(tzinfo=timezone.utc)
        if occurred_at.tzinfo is None
        else occurred_at.astimezone(timezone.utc)
    )
    lab_id = _canonical_lab_id(db, device)
    matches: list[LabSchedule] = []
    if lab_id is not None:
        schedules = (
            db.query(LabSchedule)
            .options(selectinload(LabSchedule.context))
            .filter_by(lab_id=lab_id, enabled=True)
            .all()
        )
        matches = [
            schedule
            for schedule in schedules
            if _matches_schedule(schedule, schedule.context, device.device_id, occurred_utc)
        ]

    specific_matches = [
        schedule for schedule in matches
        if schedule.context is not None
        and device.device_id in (schedule.context.workstation_ids or [])
    ]
    candidates = specific_matches or matches
    schedule = candidates[0] if len(candidates) == 1 else None
    stored_details = dict(details)
    if len(candidates) > 1:
        stored_details["attribution_issue"] = "AMBIGUOUS_SCHEDULE"
    schedule_context = schedule.context if schedule is not None else None

    attribution = ActivityAttribution(
        source_type=source_type,
        source_event_id=source_event_id,
        event_type=event_type,
        device_id=device.device_id,
        lab_id=lab_id,
        schedule_id=schedule.schedule_id if schedule is not None else None,
        schedule_name=schedule.schedule_name if schedule is not None else None,
        attribution_status=SCHEDULED if schedule is not None else UNSCHEDULED,
        subject_name=schedule_context.subject_name if schedule_context is not None else None,
        subject_ref=schedule_context.subject_ref if schedule_context is not None else None,
        batch_name=schedule_context.batch_name if schedule_context is not None else None,
        batch_ref=schedule_context.batch_ref if schedule_context is not None else None,
        teacher_admin_id=schedule_context.teacher_admin_id if schedule_context is not None else None,
        subject_username=subject_username,
        details=stored_details,
        severity=severity,
        alert_id=alert_id,
        occurred_at=occurred_utc,
        received_at=received_at.astimezone(timezone.utc),
    )
    db.add(attribution)
    return attribution
