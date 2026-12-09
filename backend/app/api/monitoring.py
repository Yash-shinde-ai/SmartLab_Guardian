from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..models.models import ApplicationUsage, Device, DeviceSession, FileActivity, WebActivity
from ..schemas.monitoring import (
    ExtensionWebEventCreate,
    FileActivityCreate,
    FileActivityListResponse,
    MonitoringAnalyticsResponse,
    PolicyDisclosureSummary,
    WebActivityCreate,
    WebActivityListResponse,
)
from ..services.activity_monitoring import (
    compute_monitoring_analytics,
    get_policy_disclosure,
    query_file_activity,
    query_web_activity,
    record_file_activity_event,
    record_monitoring_audit_access,
    record_web_activity_event,
    resolve_device_lab_map,
    serialize_file_row,
    serialize_web_row,
)
from ..services.device_auth import require_device, require_device_for_id
from .auth import get_db, require_lab_access, require_roles

router = APIRouter(prefix="/api/v1")

MONITORING_VIEW_ROLES = ("SUPER_ADMIN", "LAB_ADMIN", "LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY")


def validate_context(db: Session, device_id: str, session_id: str) -> None:
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device is not registered")
    session = db.get(DeviceSession, session_id)
    if session is None or session.device_id != device_id:
        raise HTTPException(status_code=404, detail="Device session not found")


@router.post("/web-activity", status_code=202)
def receive_web_activity(
    payload: WebActivityCreate,
    authenticated_device=Depends(require_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    from .agent_control import current_policy, device_lab

    require_device_for_id(authenticated_device, payload.device_id)
    validate_context(db, payload.device_id, payload.device_session_id)
    device = db.get(Device, payload.device_id)
    lab = device_lab(db, device) if device is not None else None
    policy = current_policy(db, (lab.lab_id if lab is not None else (device.lab_id or device.lab_name)), datetime.now(timezone.utc)) if device is not None else None
    status = record_web_activity_event(db, payload, device, policy=policy, lab=lab)
    return {"status": status}


@router.post("/file-activity", status_code=202)
def receive_file_activity(
    payload: FileActivityCreate,
    authenticated_device=Depends(require_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    require_device_for_id(authenticated_device, payload.device_id)
    validate_context(db, payload.device_id, payload.device_session_id)
    status = record_file_activity_event(db, payload)
    return {"status": status}


@router.get("/devices/{device_id}/web-activity")
def get_web_activity(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> list[dict[str, object]]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    lab_ref = device.lab_id or device.lab_name
    require_lab_access(session, lab_ref, db, "WEB_ACTIVITY", device_id)
    record_monitoring_audit_access(db, session, resource_type="WEB_ACTIVITY", resource_id=device_id, lab_id=lab_ref)
    can_view_username = session.role in {"SUPER_ADMIN", "LAB_ADMIN"}
    device_lab_map = resolve_device_lab_map(db)
    rows = (
        db.query(WebActivity)
        .filter_by(device_id=device_id)
        .order_by(WebActivity.timestamp)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [serialize_web_row(row, device_lab_map=device_lab_map, can_view_username=can_view_username).model_dump() for row in rows]


@router.get("/devices/{device_id}/file-activity")
def get_file_activity(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> list[dict[str, object]]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    lab_ref = device.lab_id or device.lab_name
    require_lab_access(session, lab_ref, db, "FILE_ACTIVITY", device_id)
    record_monitoring_audit_access(db, session, resource_type="FILE_ACTIVITY", resource_id=device_id, lab_id=lab_ref)
    can_view_username = session.role in {"SUPER_ADMIN", "LAB_ADMIN"}
    device_lab_map = resolve_device_lab_map(db)
    rows = (
        db.query(FileActivity)
        .filter_by(device_id=device_id)
        .order_by(FileActivity.timestamp)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [serialize_file_row(row, device_lab_map=device_lab_map, can_view_username=can_view_username).model_dump() for row in rows]


@router.get("/devices/{device_id}/applications")
def get_applications(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> list[dict[str, object]]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    require_lab_access(session, device.lab_id or device.lab_name, db, "APPLICATION_ACTIVITY", device_id)
    rows = (
        db.query(ApplicationUsage)
        .filter_by(device_id=device_id)
        .order_by(ApplicationUsage.started_at)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        {
            "event_id": row.event_id,
            "device_id": row.device_id,
            "device_session_id": row.device_session_id,
            "process_name": row.process_name,
            "started_at": row.started_at,
            "ended_at": row.ended_at,
            "duration_seconds": row.duration_seconds,
        }
        for row in rows
    ]


@router.get("/monitoring/web-activity", response_model=WebActivityListResponse)
def list_monitoring_web_activity(
    lab_id: str | None = Query(default=None, max_length=100),
    device_id: str | None = Query(default=None, max_length=100),
    student: str | None = Query(default=None, max_length=120),
    browser: str | None = Query(default=None, max_length=50),
    domain: str | None = Query(default=None, max_length=255),
    classification: str | None = Query(default=None, max_length=32),
    status: str | None = Query(default=None, max_length=24),
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    q: str | None = Query(default=None, max_length=200),
    include_process_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> WebActivityListResponse:
    return query_web_activity(
        db,
        session,
        lab_id=lab_id,
        device_id=device_id,
        student=student,
        browser=browser,
        domain=domain,
        classification=classification,
        status=status,
        start_time=start_time,
        end_time=end_time,
        q=q,
        include_process_only=include_process_only,
        limit=limit,
        offset=offset,
    )


@router.get("/monitoring/file-activity", response_model=FileActivityListResponse)
def list_monitoring_file_activity(
    lab_id: str | None = Query(default=None, max_length=100),
    device_id: str | None = Query(default=None, max_length=100),
    student: str | None = Query(default=None, max_length=120),
    operation: str | None = Query(default=None, max_length=30),
    file_extension: str | None = Query(default=None, max_length=50),
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> FileActivityListResponse:
    return query_file_activity(
        db,
        session,
        lab_id=lab_id,
        device_id=device_id,
        student=student,
        operation=operation,
        file_extension=file_extension,
        start_time=start_time,
        end_time=end_time,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/monitoring/analytics", response_model=MonitoringAnalyticsResponse)
def get_monitoring_analytics(
    lab_id: str | None = Query(default=None, max_length=100),
    device_id: str | None = Query(default=None, max_length=100),
    browser: str | None = Query(default=None, max_length=50),
    classification: str | None = Query(default=None, max_length=32),
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> MonitoringAnalyticsResponse:
    return compute_monitoring_analytics(
        db,
        session,
        lab_id=lab_id,
        device_id=device_id,
        browser=browser,
        classification=classification,
        start_time=start_time,
        end_time=end_time,
    )


@router.get("/monitoring/policy-disclosure", response_model=PolicyDisclosureSummary)
def monitoring_policy_disclosure(
    lab_id: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
    session=Depends(require_roles(*MONITORING_VIEW_ROLES)),
) -> PolicyDisclosureSummary:
    if lab_id is not None:
        require_lab_access(session, lab_id, db, "POLICY", lab_id)
    return get_policy_disclosure(db, lab_id=lab_id)
