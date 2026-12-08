from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..models.models import (
    ActivityAttribution,
    AdminLabAssignment,
    AdminSession,
    Alert,
    Device,
    Lab,
    LabSchedule,
    LabScheduleContext,
)
from ..schemas.activity import ActivityReportItem, ActivityReportResponse
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1/activity", tags=["activity"])


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _canonical_device_lab_id(db: Session, device: Device) -> str | None:
    if device.lab_id is not None and db.get(Lab, device.lab_id) is not None:
        return device.lab_id
    lab_name = (device.lab_name or "").strip()
    if not lab_name:
        return None
    lab = db.get(Lab, lab_name) or db.query(Lab).filter_by(name=lab_name).first()
    return lab.lab_id if lab is not None else None


@router.get("/reports", response_model=ActivityReportResponse)
def get_activity_report(
    response: Response,
    lab_id: str | None = Query(default=None, max_length=100),
    device_id: str | None = Query(default=None, max_length=100),
    schedule_id: str | None = Query(default=None, max_length=36),
    subject_ref: str | None = Query(default=None, max_length=100),
    batch_ref: str | None = Query(default=None, max_length=100),
    event_type: str | None = Query(default=None, max_length=50),
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    scheduled: bool | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(
        require_roles(
            "SUPER_ADMIN",
            "LAB_ADMIN",
            "LAB_ASSISTANT",
            "SUBJECT_TEACHER",
            "FACULTY",
        )
    ),
) -> ActivityReportResponse:
    response.headers["Cache-Control"] = "no-store, private"
    normalized_start = _as_utc(start_time) if start_time is not None else None
    normalized_end = _as_utc(end_time) if end_time is not None else None
    if normalized_start is not None and normalized_end is not None and normalized_start > normalized_end:
        raise HTTPException(status_code=400, detail="start_time must be earlier than or equal to end_time")

    query = (
        db.query(ActivityAttribution, Alert.title, Alert.severity)
        .outerjoin(Alert, Alert.alert_id == ActivityAttribution.alert_id)
    )
    if session.role != "SUPER_ADMIN":
        assigned_lab_ids = [
            row[0]
            for row in db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .all()
        ]
        if not assigned_lab_ids:
            return ActivityReportResponse(items=[], total=0, limit=limit, offset=offset)
        query = query.filter(ActivityAttribution.lab_id.in_(assigned_lab_ids))

    if session.role == "SUBJECT_TEACHER":
        query = query.filter(
            ActivityAttribution.teacher_admin_id == session.admin_id,
            ActivityAttribution.attribution_status == "SCHEDULED",
        )

    if lab_id is not None:
        if db.get(Lab, lab_id) is None:
            raise HTTPException(status_code=404, detail="Laboratory not found")
        require_lab_access(session, lab_id, db, "ACTIVITY_REPORT", "collection")
        query = query.filter(ActivityAttribution.lab_id == lab_id)

    if device_id is not None:
        device = db.get(Device, device_id)
        if device is None or device.decommissioned_at is not None:
            raise HTTPException(status_code=404, detail="Workstation not found")
        device_lab_id = _canonical_device_lab_id(db, device)
        if device_lab_id is None:
            raise HTTPException(status_code=409, detail="Workstation laboratory is unavailable")
        require_lab_access(session, device_lab_id, db, "ACTIVITY_REPORT", device_id)
        if lab_id is not None and device_lab_id != lab_id:
            raise HTTPException(status_code=400, detail="Workstation does not belong to the requested laboratory")
        query = query.filter(ActivityAttribution.device_id == device_id)

    if schedule_id is not None:
        schedule = db.get(LabSchedule, schedule_id)
        if schedule is None:
            raise HTTPException(status_code=404, detail="Schedule not found")
        require_lab_access(session, schedule.lab_id, db, "ACTIVITY_REPORT", schedule_id)
        if session.role == "SUBJECT_TEACHER":
            context = db.get(LabScheduleContext, schedule_id)
            if context is None or context.teacher_admin_id != session.admin_id:
                raise HTTPException(status_code=403, detail="Schedule access denied")
        query = query.filter(ActivityAttribution.schedule_id == schedule_id)

    if subject_ref is not None:
        query = query.filter(ActivityAttribution.subject_ref == subject_ref)
    if batch_ref is not None:
        query = query.filter(ActivityAttribution.batch_ref == batch_ref)
    if event_type is not None:
        query = query.filter(ActivityAttribution.event_type == event_type)
    if normalized_start is not None:
        query = query.filter(ActivityAttribution.occurred_at >= normalized_start)
    if normalized_end is not None:
        query = query.filter(ActivityAttribution.occurred_at <= normalized_end)
    if scheduled is not None:
        status_value = "SCHEDULED" if scheduled else "UNSCHEDULED_LAB_ACTIVITY"
        query = query.filter(ActivityAttribution.attribution_status == status_value)

    total = query.with_entities(func.count(ActivityAttribution.id)).scalar() or 0
    rows = (
        query.order_by(ActivityAttribution.occurred_at.desc(), ActivityAttribution.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    can_view_username = session.role in {"LAB_ADMIN", "SUPER_ADMIN"}
    return ActivityReportResponse(
        items=[
            ActivityReportItem(
                event_id=attribution.source_event_id,
                source_type=attribution.source_type,
                event_type=attribution.event_type,
                occurred_at=attribution.occurred_at,
                received_at=attribution.received_at,
                device_id=attribution.device_id,
                lab_id=attribution.lab_id,
                schedule_id=attribution.schedule_id,
                schedule_name=attribution.schedule_name,
                subject_name=attribution.subject_name,
                subject_ref=attribution.subject_ref,
                batch_name=attribution.batch_name,
                batch_ref=attribution.batch_ref,
                teacher_admin_id=attribution.teacher_admin_id,
                attribution_status=attribution.attribution_status,
                subject_username=attribution.subject_username if can_view_username else None,
                details=attribution.details,
                severity=attribution.severity,
                alert_id=attribution.alert_id,
                alert_title=alert_title,
                alert_severity=alert_severity,
            )
            for attribution, alert_title, alert_severity in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
