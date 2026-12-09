from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.database import commit_with_rollback, get_db
from ..models.models import (
    AdminAccount,
    AdminLabAssignment,
    AuthorizationAuditEvent,
    DecisionEvent,
    Device,
    Lab,
    LabSchedule,
    LabScheduleContext,
    MonitoringPolicy,
    RosterEntry,
    WorkstationOverride,
)
from ..schemas.decision import (
    DecisionCreate,
    OverrideCreate,
    OverrideExtend,
    OverrideResponse,
    PolicyCreate,
    PolicyResponse,
    PolicyStatusUpdate,
    ScheduleCreate,
    ScheduleResponse,
    ScheduleTeacherResponse,
    _as_utc,
)
from ..services.device_sessions import resolve_device_session_id
from ..services.device_auth import require_device, require_device_for_id
from ..services.intelligence import is_policy_in_window, select_active_monitoring_policy
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1")


def _device(db: Session, device_id: str) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


def _device_lab(device: Device) -> str:
    return device.lab_id or device.lab_name


def _authorize_resource(db: Session, session, lab_id: str, resource_type: str, resource_id: str) -> None:
    require_lab_access(session, lab_id, db, resource_type, resource_id)


def _record_audit_event(
    db: Session,
    admin_id: str,
    resource_type: str,
    resource_id: str,
    lab_id: str,
    result: str = "ALLOWED",
) -> None:
    db.add(
        AuthorizationAuditEvent(
            event_id=str(uuid4()),
            admin_id=admin_id,
            resource_type=resource_type,
            resource_id=resource_id,
            resource_lab_id=lab_id,
            result=result,
        )
    )


def _resolve_canonical_lab_id(db: Session, device: Device) -> str | None:
    if device.lab_id:
        lab = db.get(Lab, device.lab_id)
        if lab is not None:
            return lab.lab_id
    lab_ref = (device.lab_name or "").strip()
    if not lab_ref:
        return None
    lab = db.get(Lab, lab_ref) or db.query(Lab).filter_by(name=lab_ref).first()
    return lab.lab_id if lab is not None else None


def _format_override_audit_resource_id(device_id: str, override_id: str) -> str:
    combined = f"{device_id}:{override_id}"
    return combined if len(combined) <= 100 else override_id


def _latest_policy_version(db: Session, lab_id: str | None, policy_name: str) -> MonitoringPolicy | None:
    return (
        db.query(MonitoringPolicy)
        .filter_by(policy_name=policy_name, lab_id=lab_id)
        .order_by(MonitoringPolicy.version.desc())
        .first()
    )


def _is_policy_archived(policy: MonitoringPolicy, now_utc: datetime) -> bool:
    if policy.enabled or policy.effective_until is None:
        return False
    return _as_utc(policy.effective_until) <= now_utc


def _validate_schedule_context(
    db: Session,
    lab_id: str,
    payload: ScheduleCreate,
    *,
    resolved_teacher_id: str | None = None,
) -> AdminAccount | None:
    teacher: AdminAccount | None = None
    teacher_id = resolved_teacher_id if resolved_teacher_id is not None else payload.teacher_admin_id
    if teacher_id is not None:
        teacher = db.get(AdminAccount, teacher_id)
        if teacher is None or teacher.role != "SUBJECT_TEACHER" or not teacher.enabled:
            raise HTTPException(status_code=422, detail="teacher_admin_id must identify an enabled Subject Teacher")
        assignment = (
            db.query(AdminLabAssignment.assignment_id)
            .filter_by(admin_id=teacher.admin_id, lab_id=lab_id, active=True)
            .first()
        )
        if assignment is None:
            raise HTTPException(status_code=422, detail="Subject Teacher must be assigned to the schedule laboratory")

    for device_id in payload.workstation_ids:
        device = db.get(Device, device_id)
        if (
            device is None
            or device.decommissioned_at is not None
            or _resolve_canonical_lab_id(db, device) != lab_id
        ):
            raise HTTPException(
                status_code=422,
                detail="Every scheduled workstation must be active and belong to the schedule laboratory",
            )
    return teacher


def _teacher_names_for_contexts(db: Session, contexts: list[LabScheduleContext]) -> dict[str, str]:
    teacher_ids = sorted({ctx.teacher_admin_id for ctx in contexts if ctx.teacher_admin_id})
    if not teacher_ids:
        return {}
    rows = (
        db.query(AdminAccount.admin_id, AdminAccount.username)
        .filter(AdminAccount.admin_id.in_(teacher_ids))
        .all()
    )
    return {admin_id: username for admin_id, username in rows}


def _schedule_response(
    schedule: LabSchedule,
    context: LabScheduleContext | None,
    *,
    teacher_name: str | None = None,
) -> ScheduleResponse:
    return ScheduleResponse(
        schedule_id=schedule.schedule_id,
        lab_id=schedule.lab_id,
        schedule_name=schedule.schedule_name,
        description=schedule.description,
        weekday=schedule.weekday,
        schedule_date=schedule.schedule_date,
        start_time=schedule.start_time,
        end_time=schedule.end_time,
        enabled=schedule.enabled,
        subject_name=context.subject_name if context else None,
        subject_ref=context.subject_ref if context else None,
        batch_name=context.batch_name if context else None,
        batch_ref=context.batch_ref if context else None,
        teacher_admin_id=context.teacher_admin_id if context else None,
        workstation_ids=context.workstation_ids if context else [],
        created_by=context.created_by if context else None,
        teacher_name=teacher_name,
    )


@router.get("/schedules/teachers", response_model=list[ScheduleTeacherResponse])
def list_schedule_teachers(
    lab_id: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "SUBJECT_TEACHER", "LAB_ASSISTANT", "FACULTY")),
) -> list[ScheduleTeacherResponse]:
    """List enabled Subject Teachers assigned to the caller's authorized laboratory scope."""
    if lab_id is not None:
        lab = db.get(Lab, lab_id)
        if lab is None or not lab.active:
            raise HTTPException(status_code=404, detail="Laboratory not found")
        _authorize_resource(db, session, lab_id, "SCHEDULE", lab_id)
        allowed_lab_ids = {lab_id}
    elif session.role == "SUPER_ADMIN":
        allowed_lab_ids = {
            row[0] for row in db.query(Lab.lab_id).filter(Lab.active.is_(True)).all()
        }
    else:
        allowed_lab_ids = {
            row[0]
            for row in db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .all()
        }

    if not allowed_lab_ids:
        return []

    if session.role == "SUBJECT_TEACHER":
        caller = db.get(AdminAccount, session.admin_id)
        if caller is None or not caller.enabled or caller.role != "SUBJECT_TEACHER":
            return []
        caller_labs = sorted(
            lab
            for (lab,) in db.query(AdminLabAssignment.lab_id)
            .filter(
                AdminLabAssignment.admin_id == caller.admin_id,
                AdminLabAssignment.active.is_(True),
                AdminLabAssignment.lab_id.in_(allowed_lab_ids),
            )
            .all()
        )
        if not caller_labs:
            return []
        return [
            ScheduleTeacherResponse(
                admin_id=caller.admin_id,
                username=caller.username,
                role=caller.role,
                lab_ids=caller_labs,
            )
        ]

    assignments = (
        db.query(AdminLabAssignment.admin_id, AdminLabAssignment.lab_id)
        .filter(
            AdminLabAssignment.active.is_(True),
            AdminLabAssignment.lab_id.in_(allowed_lab_ids),
        )
        .all()
    )
    labs_by_teacher: dict[str, set[str]] = {}
    for admin_id, assigned_lab_id in assignments:
        labs_by_teacher.setdefault(admin_id, set()).add(assigned_lab_id)
    if not labs_by_teacher:
        return []

    teachers = (
        db.query(AdminAccount)
        .filter(
            AdminAccount.admin_id.in_(labs_by_teacher.keys()),
            AdminAccount.role == "SUBJECT_TEACHER",
            AdminAccount.enabled.is_(True),
        )
        .order_by(AdminAccount.username.asc(), AdminAccount.admin_id.asc())
        .all()
    )
    return [
        ScheduleTeacherResponse(
            admin_id=teacher.admin_id,
            username=teacher.username,
            role=teacher.role,
            lab_ids=sorted(labs_by_teacher.get(teacher.admin_id, set())),
        )
        for teacher in teachers
    ]


@router.post("/labs/{lab_id}/schedules", response_model=ScheduleResponse)
def create_schedule(
    lab_id: str,
    payload: ScheduleCreate,
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "SUBJECT_TEACHER")),
):
    if payload.lab_id != lab_id:
        raise HTTPException(status_code=400, detail="Lab path and payload do not match")
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise HTTPException(status_code=404, detail="Laboratory not found")
    _authorize_resource(db, _session, lab_id, "SCHEDULE", lab_id)
    if not lab.active:
        raise HTTPException(status_code=400, detail="Laboratory is inactive")
    effective_teacher_id = payload.teacher_admin_id
    if _session.role == "SUBJECT_TEACHER":
        if payload.teacher_admin_id is not None and payload.teacher_admin_id != _session.admin_id:
            raise HTTPException(
                status_code=403,
                detail="Subject Teachers can only create schedules assigned to themselves",
            )
        effective_teacher_id = _session.admin_id
    teacher = _validate_schedule_context(db, lab_id, payload, resolved_teacher_id=effective_teacher_id)
    schedule_values = payload.model_dump(
        exclude={
            "subject_name",
            "subject_ref",
            "batch_name",
            "batch_ref",
            "teacher_admin_id",
            "workstation_ids",
        }
    )
    schedule = LabSchedule(
        schedule_id=str(uuid4()),
        **schedule_values,
    )
    context = LabScheduleContext(
        schedule_id=schedule.schedule_id,
        subject_name=payload.subject_name,
        subject_ref=payload.subject_ref,
        batch_name=payload.batch_name,
        batch_ref=payload.batch_ref,
        teacher_admin_id=effective_teacher_id,
        workstation_ids=payload.workstation_ids,
        created_by=_session.admin_id,
    )
    db.add_all([schedule, context])
    _record_audit_event(db, _session.admin_id, "SCHEDULE", schedule.schedule_id, schedule.lab_id)
    commit_with_rollback(db)
    db.refresh(schedule)
    db.refresh(context)
    return _schedule_response(schedule, context, teacher_name=teacher.username if teacher else None)


@router.get("/labs/{lab_id}/schedules", response_model=list[ScheduleResponse])
def list_schedules(
    lab_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "LAB_ASSISTANT", "FACULTY", "SUBJECT_TEACHER")),
):
    if db.get(Lab, lab_id) is None:
        raise HTTPException(status_code=404, detail="Laboratory not found")
    _authorize_resource(db, _session, lab_id, "SCHEDULE", lab_id)
    query = db.query(LabSchedule).filter_by(lab_id=lab_id)
    if _session.role == "SUBJECT_TEACHER":
        query = query.join(LabScheduleContext).filter(
            LabScheduleContext.teacher_admin_id == _session.admin_id
        )
    schedules = (
        query
        .order_by(LabSchedule.schedule_id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    contexts = {
        row.schedule_id: row
        for row in db.query(LabScheduleContext)
        .filter(LabScheduleContext.schedule_id.in_([row.schedule_id for row in schedules]))
        .all()
    } if schedules else {}
    teacher_names = _teacher_names_for_contexts(db, list(contexts.values()))
    return [
        _schedule_response(
            row,
            ctx,
            teacher_name=teacher_names.get(ctx.teacher_admin_id) if ctx and ctx.teacher_admin_id else None,
        )
        for row in schedules
        for ctx in (contexts.get(row.schedule_id),)
    ]


@router.put("/schedules/{schedule_id}", response_model=ScheduleResponse)
def update_schedule(
    schedule_id: str,
    payload: ScheduleCreate,
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "SUBJECT_TEACHER")),
):
    schedule = db.get(LabSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(status_code=404, detail="Schedule not found")
    _authorize_resource(db, _session, schedule.lab_id, "SCHEDULE", schedule_id)
    if payload.lab_id != schedule.lab_id:
        raise HTTPException(status_code=403, detail="Schedule laboratory cannot be changed")
    lab = db.get(Lab, schedule.lab_id)
    if lab is not None and not lab.active:
        raise HTTPException(status_code=400, detail="Laboratory is inactive")
    context = db.get(LabScheduleContext, schedule_id)
    if _session.role == "SUBJECT_TEACHER":
        if context is None or context.teacher_admin_id != _session.admin_id:
            raise HTTPException(status_code=403, detail="Subject Teachers can only edit their own schedules")
        if payload.teacher_admin_id is not None and payload.teacher_admin_id != _session.admin_id:
            raise HTTPException(
                status_code=403,
                detail="Subject Teachers cannot reassign schedules to another teacher",
            )
        effective_teacher_id: str | None = _session.admin_id
    else:
        effective_teacher_id = payload.teacher_admin_id

    teacher = _validate_schedule_context(db, schedule.lab_id, payload, resolved_teacher_id=effective_teacher_id)
    values = payload.model_dump()
    context_values = {
        key: values.pop(key)
        for key in (
            "subject_name",
            "subject_ref",
            "batch_name",
            "batch_ref",
            "teacher_admin_id",
            "workstation_ids",
        )
    }
    context_values["teacher_admin_id"] = effective_teacher_id
    for key, value in values.items():
        setattr(schedule, key, value)
    if context is None:
        context = LabScheduleContext(schedule_id=schedule_id, created_by=_session.admin_id, **context_values)
        db.add(context)
    else:
        for key, value in context_values.items():
            setattr(context, key, value)
    _record_audit_event(db, _session.admin_id, "SCHEDULE", schedule.schedule_id, schedule.lab_id)
    commit_with_rollback(db)
    db.refresh(schedule)
    db.refresh(context)
    return _schedule_response(schedule, context, teacher_name=teacher.username if teacher else None)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: str,
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "SUBJECT_TEACHER")),
):
    schedule = db.get(LabSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(status_code=404, detail="Schedule not found")
    _authorize_resource(db, _session, schedule.lab_id, "SCHEDULE", schedule_id)
    if _session.role == "SUBJECT_TEACHER":
        context = db.get(LabScheduleContext, schedule_id)
        if context is None or context.teacher_admin_id != _session.admin_id:
            raise HTTPException(status_code=403, detail="Subject Teachers can only delete their own schedules")
    # SQLite does not enforce ON DELETE CASCADE, so remove dependent roster explicitly; context cascades via ORM.
    db.query(RosterEntry).filter(RosterEntry.schedule_id == schedule_id).delete(synchronize_session=False)
    lab_id = schedule.lab_id
    db.delete(schedule)
    _record_audit_event(db, _session.admin_id, "SCHEDULE", schedule_id, lab_id)
    commit_with_rollback(db)
    return {"status": "deleted"}


@router.post("/policies", response_model=dict)
def create_policy(payload: PolicyCreate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    lab_id = payload.lab_id
    if lab_id is None:
        device = db.get(Device, session.device_id) if session.device_id else None
        lab_id = _device_lab(device) if device else None
    lab = db.get(Lab, lab_id) if lab_id is not None else None
    if lab_id is None or lab is None:
        raise HTTPException(status_code=400, detail="A valid laboratory is required")
    _authorize_resource(db, session, lab_id, "POLICY", payload.policy_name)
    if not lab.active:
        raise HTTPException(status_code=400, detail="Laboratory is inactive")
    if payload.effective_until is not None and _as_utc(payload.effective_until) <= payload.effective_from:
        raise HTTPException(status_code=400, detail="effective_until must be later than effective_from")
    latest = _latest_policy_version(db, lab_id, payload.policy_name)
    if latest is not None and (latest.effective_until is None or _as_utc(latest.effective_until) > payload.effective_from):
        latest.effective_until = payload.effective_from
    policy = MonitoringPolicy(
        policy_id=str(uuid4()),
        version=(latest.version + 1) if latest else 1,
        created_by=session.admin_id,
        protected_workloads=",".join(sorted(set(payload.protected_workloads))),
        restricted_applications=",".join(payload.restricted_applications),
        restricted_domains=",".join(payload.restricted_domains),
        privacy_excluded_domains=",".join(payload.privacy_excluded_domains),
        lab_id=lab_id,
        **{
            key: value
            for key, value in payload.model_dump().items()
            if key not in {"protected_workloads", "restricted_applications", "restricted_domains", "privacy_excluded_domains", "lab_id"}
        },
    )
    db.add(policy)
    _record_audit_event(db, session.admin_id, "POLICY", policy.policy_id, lab_id)
    commit_with_rollback(db)
    return {"policy_id": policy.policy_id, "version": policy.version}


@router.put("/policies/{policy_id}", response_model=dict)
def revise_policy(policy_id: str, payload: PolicyCreate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    previous = db.get(MonitoringPolicy, policy_id)
    if previous is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    if previous.lab_id is None:
        raise HTTPException(status_code=403, detail="Policy has no laboratory scope")
    _authorize_resource(db, session, previous.lab_id, "POLICY", policy_id)
    if payload.lab_id is not None and payload.lab_id != previous.lab_id:
        raise HTTPException(status_code=403, detail="Policy laboratory cannot be changed")
    lab = db.get(Lab, previous.lab_id)
    latest = _latest_policy_version(db, previous.lab_id, previous.policy_name)
    if latest is not None and latest.policy_id != previous.policy_id:
        raise HTTPException(status_code=409, detail="Policy version has already been superseded; revise the latest version instead")
    if _is_policy_archived(previous, datetime.now(timezone.utc)):
        raise HTTPException(status_code=409, detail="Archived policy cannot be revised; create a new policy instead")
    if lab is not None and not lab.active:
        raise HTTPException(status_code=400, detail="Laboratory is inactive")
    if payload.policy_name != previous.policy_name:
        raise HTTPException(status_code=400, detail="Policy name cannot be changed when creating a revision")
    if payload.effective_from < _as_utc(previous.effective_from):
        raise HTTPException(status_code=400, detail="Revised policy effective_from cannot precede the current version's effective_from")
    if payload.effective_until is not None and _as_utc(payload.effective_until) <= payload.effective_from:
        raise HTTPException(status_code=400, detail="effective_until must be later than effective_from")
    previous.effective_until = payload.effective_from
    policy = MonitoringPolicy(
        policy_id=str(uuid4()),
        version=(latest.version + 1) if latest else previous.version + 1,
        created_by=session.admin_id,
        protected_workloads=",".join(sorted(set(payload.protected_workloads))),
        restricted_applications=",".join(payload.restricted_applications),
        restricted_domains=",".join(payload.restricted_domains),
        privacy_excluded_domains=",".join(payload.privacy_excluded_domains),
        lab_id=previous.lab_id,
        **{
            key: value
            for key, value in payload.model_dump().items()
            if key not in {"protected_workloads", "restricted_applications", "restricted_domains", "privacy_excluded_domains", "lab_id"}
        },
    )
    db.add(policy)
    _record_audit_event(db, session.admin_id, "POLICY", policy.policy_id, previous.lab_id)
    commit_with_rollback(db)
    return {"policy_id": policy.policy_id, "version": policy.version}


@router.patch("/policies/{policy_id}/status", response_model=dict)
def update_policy_status(
    policy_id: str,
    payload: PolicyStatusUpdate,
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
):
    target = db.get(MonitoringPolicy, policy_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    if target.lab_id is None:
        raise HTTPException(status_code=403, detail="Policy has no laboratory scope")
    _authorize_resource(db, session, target.lab_id, "POLICY", policy_id)
    now_utc = datetime.now(timezone.utc)
    latest = _latest_policy_version(db, target.lab_id, target.policy_name)
    if latest is not None and latest.policy_id != target.policy_id:
        raise HTTPException(status_code=409, detail="Policy version has already been superseded")
    if _is_policy_archived(target, now_utc):
        raise HTTPException(status_code=409, detail="Archived policy cannot change status")
    if payload.enabled:
        lab = db.get(Lab, target.lab_id)
        if lab is not None and not lab.active:
            raise HTTPException(status_code=400, detail="Laboratory is inactive")
    if target.enabled == payload.enabled:
        return {"policy_id": target.policy_id, "version": target.version, "enabled": target.enabled}

    prev_from = _as_utc(target.effective_from)
    effective_from = now_utc if prev_from is None or now_utc >= prev_from else prev_from
    existing_until = _as_utc(target.effective_until)
    target.effective_until = effective_from
    next_until = existing_until if existing_until is not None and existing_until > effective_from else None

    revised = MonitoringPolicy(
        policy_id=str(uuid4()),
        lab_id=target.lab_id,
        policy_name=target.policy_name,
        version=(latest.version + 1) if latest else target.version + 1,
        effective_from=effective_from,
        effective_until=next_until,
        idle_threshold_seconds=target.idle_threshold_seconds,
        minimum_confidence=target.minimum_confidence,
        warning_duration_seconds=target.warning_duration_seconds,
        allowed_shutdown_start=target.allowed_shutdown_start,
        allowed_shutdown_end=target.allowed_shutdown_end,
        protected_workloads=target.protected_workloads,
        restricted_applications=target.restricted_applications,
        restricted_domains=target.restricted_domains,
        enforce_restrictions=target.enforce_restrictions,
        capture_full_url=getattr(target, "capture_full_url", True),
        privacy_excluded_domains=getattr(target, "privacy_excluded_domains", ""),
        web_retention_days=getattr(target, "web_retention_days", 30),
        file_retention_days=getattr(target, "file_retention_days", 30),
        presence_required=target.presence_required,
        enabled=payload.enabled,
        created_by=session.admin_id,
    )
    db.add(revised)
    audit_type = "POLICY_ENABLE" if payload.enabled else "POLICY_DISABLE"
    _record_audit_event(db, session.admin_id, audit_type, revised.policy_id, target.lab_id, "ALLOWED")
    commit_with_rollback(db)
    return {"policy_id": revised.policy_id, "version": revised.version, "enabled": revised.enabled}


@router.delete("/policies/{policy_id}", response_model=dict)
def archive_policy(
    policy_id: str,
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
):
    target = db.get(MonitoringPolicy, policy_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    if target.lab_id is None:
        raise HTTPException(status_code=403, detail="Policy has no laboratory scope")
    _authorize_resource(db, session, target.lab_id, "POLICY", policy_id)
    latest = _latest_policy_version(db, target.lab_id, target.policy_name)
    if latest is not None and latest.policy_id != target.policy_id:
        raise HTTPException(status_code=409, detail="Only the latest policy version can be archived")
    now_utc = datetime.now(timezone.utc)
    if _is_policy_archived(target, now_utc):
        return {"status": "archived", "policy_id": target.policy_id, "version": target.version}

    prev_from = _as_utc(target.effective_from)
    archive_at = now_utc if prev_from is None or now_utc >= prev_from else prev_from
    target.enabled = False
    target.effective_until = archive_at
    _record_audit_event(db, session.admin_id, "POLICY_ARCHIVE", target.policy_id, target.lab_id, "ALLOWED")
    commit_with_rollback(db)
    return {"status": "archived", "policy_id": target.policy_id, "version": target.version}


@router.get("/policies")
def list_policies(
    lab_id: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
    active_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    if lab_id is not None:
        if db.get(Lab, lab_id) is None:
            raise HTTPException(status_code=404, detail="Laboratory not found")
        _authorize_resource(db, _session, lab_id, "POLICY", lab_id)

    query = db.query(MonitoringPolicy)
    if _session.role != "SUPER_ADMIN":
        lab_ids = [assignment.lab_id for assignment in db.query(AdminLabAssignment).filter_by(admin_id=_session.admin_id, active=True)]
        query = query.filter(MonitoringPolicy.lab_id.in_(lab_ids))
    if lab_id is not None:
        query = query.filter(MonitoringPolicy.lab_id == lab_id)
    if enabled is not None:
        query = query.filter(MonitoringPolicy.enabled.is_(enabled))

    ordered = query.order_by(MonitoringPolicy.policy_name, MonitoringPolicy.version.desc())
    if active_only:
        now_utc = datetime.now(timezone.utc)
        rows = [p for p in ordered.all() if p.enabled and is_policy_in_window(p, now_utc)]
        return rows[offset : offset + limit]
    return ordered.offset(offset).limit(limit).all()


@router.get("/policies/{policy_id}", response_model=PolicyResponse)
def get_policy(
    policy_id: str,
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    policy = db.get(MonitoringPolicy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    if policy.lab_id is None:
        if _session.role != "SUPER_ADMIN":
            raise HTTPException(status_code=403, detail="Policy has no laboratory scope")
        return policy
    _authorize_resource(db, _session, policy.lab_id, "POLICY", policy_id)
    return policy


@router.get("/labs/{lab_id}/effective-policy", response_model=PolicyResponse | None)
def get_lab_effective_policy(
    lab_id: str,
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise HTTPException(status_code=404, detail="Laboratory not found")
    _authorize_resource(db, _session, lab_id, "POLICY", lab_id)
    probe_device = Device(
        device_id=f"PROBE-{lab_id}",
        pc_number=f"PROBE-{lab_id}",
        device_name=f"PROBE-{lab_id}",
        lab_name=lab.name,
        lab_id=lab.lab_id,
    )
    return select_active_monitoring_policy(db, probe_device, datetime.now(timezone.utc))


@router.post("/devices/{device_id}/overrides", response_model=OverrideResponse)
def create_override(device_id: str, payload: OverrideCreate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    device = _device(db, device_id)
    _authorize_resource(db, session, _device_lab(device), "DEVICE", device_id)
    now = datetime.now(timezone.utc)
    if payload.expires_at <= now:
        raise HTTPException(status_code=400, detail="Override must expire in the future")
    override = WorkstationOverride(
        override_id=str(uuid4()),
        device_id=device_id,
        admin_session_id=session.admin_session_id,
        reason=payload.reason,
        started_at=now,
        expires_at=payload.expires_at,
        status="ACTIVE",
    )
    db.add(override)
    canonical_lab_id = _resolve_canonical_lab_id(db, device)
    if canonical_lab_id:
        _record_audit_event(
            db,
            session.admin_id,
            "OVERRIDE_CREATE",
            _format_override_audit_resource_id(device_id, override.override_id),
            canonical_lab_id,
            "ALLOWED",
        )
    commit_with_rollback(db)
    db.refresh(override)
    return override


@router.get("/devices/{device_id}/overrides", response_model=list[OverrideResponse])
def list_overrides(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)
    now = datetime.now(timezone.utc)
    active_overrides = db.query(WorkstationOverride).filter_by(device_id=device_id, status="ACTIVE").all()
    changed = False
    for override in active_overrides:
        expires_at = _as_utc(override.expires_at)
        if expires_at is not None and expires_at <= now:
            override.status = "EXPIRED"
            changed = True
    if changed:
        db.commit()
    return (
        db.query(WorkstationOverride)
        .filter_by(device_id=device_id)
        .order_by(WorkstationOverride.started_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.post("/overrides/{override_id}/extend", response_model=OverrideResponse)
def extend_override(
    override_id: str,
    payload: OverrideExtend,
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    override = db.get(WorkstationOverride, override_id)
    if override is None:
        raise HTTPException(status_code=404, detail="Override not found")
    device = _device(db, override.device_id)
    _authorize_resource(db, session, _device_lab(device), "OVERRIDE", override_id)

    now = datetime.now(timezone.utc)
    current_status = (override.status or "").upper()
    current_expires = _as_utc(override.expires_at)

    if current_status != "ACTIVE":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot extend override with status {current_status}",
        )
    if current_expires is not None and current_expires <= now:
        override.status = "EXPIRED"
        commit_with_rollback(db)
        raise HTTPException(
            status_code=409,
            detail="Cannot extend an expired override",
        )

    if payload.expires_at <= now:
        raise HTTPException(status_code=400, detail="Extended override must expire in the future")
    if current_expires is not None and payload.expires_at <= current_expires:
        raise HTTPException(
            status_code=400,
            detail="Extended expiration must be later than current expiration",
        )

    next_reason = payload.reason if payload.reason is not None else override.reason
    updated_count = (
        db.query(WorkstationOverride)
        .filter(
            WorkstationOverride.override_id == override_id,
            WorkstationOverride.status == "ACTIVE",
        )
        .update(
            {
                "expires_at": payload.expires_at,
                "admin_session_id": session.admin_session_id,
                "reason": next_reason,
            },
            synchronize_session=False,
        )
    )
    if updated_count == 0:
        db.rollback()
        db.refresh(override)
        raise HTTPException(
            status_code=409,
            detail=f"Cannot extend override with status {(override.status or '').upper()}",
        )

    canonical_lab_id = _resolve_canonical_lab_id(db, device)
    if canonical_lab_id:
        _record_audit_event(
            db,
            session.admin_id,
            "OVERRIDE_EXTEND",
            _format_override_audit_resource_id(device.device_id, override_id),
            canonical_lab_id,
            "ALLOWED",
        )
    commit_with_rollback(db)
    db.refresh(override)
    return override


@router.delete("/overrides/{override_id}")
def cancel_override(override_id: str, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    override = db.get(WorkstationOverride, override_id)
    if override is None:
        raise HTTPException(status_code=404, detail="Override not found")
    device = _device(db, override.device_id)
    _authorize_resource(db, _session, _device_lab(device), "OVERRIDE", override_id)
    current_status = (override.status or "").upper()
    if current_status == "CANCELLED":
        return {"status": "CANCELLED"}
    now = datetime.now(timezone.utc)
    current_expires = _as_utc(override.expires_at)
    if current_status == "EXPIRED" or (
        current_status == "ACTIVE" and current_expires is not None and current_expires <= now
    ):
        if override.status != "EXPIRED":
            override.status = "EXPIRED"
            commit_with_rollback(db)
        raise HTTPException(status_code=409, detail="Cannot cancel an expired override")
    if current_status != "ACTIVE":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot cancel override with status {current_status}",
        )

    updated_count = (
        db.query(WorkstationOverride)
        .filter(
            WorkstationOverride.override_id == override_id,
            WorkstationOverride.status == "ACTIVE",
        )
        .update({"status": "CANCELLED"}, synchronize_session=False)
    )
    if updated_count == 0:
        db.rollback()
        db.refresh(override)
        if (override.status or "").upper() == "CANCELLED":
            return {"status": "CANCELLED"}
        raise HTTPException(
            status_code=409,
            detail=f"Cannot cancel override with status {(override.status or '').upper()}",
        )

    canonical_lab_id = _resolve_canonical_lab_id(db, device)
    if canonical_lab_id:
        _record_audit_event(
            db,
            _session.admin_id,
            "OVERRIDE_CANCEL",
            _format_override_audit_resource_id(device.device_id, override_id),
            canonical_lab_id,
            "ALLOWED",
        )
    commit_with_rollback(db)
    return {"status": "CANCELLED"}


@router.post("/decisions", status_code=202)
async def record_decision(
    payload: DecisionCreate,
    authenticated_device=Depends(require_device),
    db: Session = Depends(get_db),
):
    require_device_for_id(authenticated_device, payload.device_id)
    device = _device(db, payload.device_id)
    if db.get(DecisionEvent, payload.event_id) is not None:
        return {"status": "already_accepted"}

    resolved_session_id = resolve_device_session_id(
        db,
        device.device_id,
        payload.device_session_id,
        allow_inactive=False,
    )

    latest_decision = (
        db.query(DecisionEvent)
        .filter_by(device_id=device.device_id)
        .order_by(DecisionEvent.recorded_at.desc())
        .first()
    )
    latest_recorded_at = latest_decision.recorded_at if latest_decision else None
    if latest_recorded_at is not None and latest_recorded_at.tzinfo is None:
        latest_recorded_at = latest_recorded_at.replace(tzinfo=timezone.utc)
    is_latest = (latest_recorded_at is None) or (payload.recorded_at >= latest_recorded_at)

    now_utc = datetime.now(timezone.utc)
    age_seconds = (now_utc - payload.recorded_at).total_seconds()
    is_fresh = (-300.0 <= age_seconds <= 120.0)

    if is_latest and is_fresh:
        device.last_seen_at = now_utc

    values = payload.model_dump()
    values["device_session_id"] = resolved_session_id
    decision_event = DecisionEvent(**values)
    db.add(decision_event)
    commit_with_rollback(db)
    db.refresh(decision_event)

    if is_latest and is_fresh:
        from ..services.connection_manager import manager
        await manager.broadcast({
            "type": "state.changed",
            "timestamp": now_utc.isoformat(),
            "device_id": device.device_id,
            "lab_id": device.lab_id,
            "data": {
                "state": decision_event.state,
                "decision": decision_event.decision,
                "reason": decision_event.reason,
                "policy_id": decision_event.policy_id,
                "policy_version": decision_event.policy_version,
                "recorded_at": decision_event.recorded_at.isoformat() if decision_event.recorded_at else None,
            }
        }, lab_id=device.lab_id)

    return {"status": "accepted"}


@router.get("/devices/{device_id}/state")
def current_state(device_id: str, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    import os
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DEVICE", device_id)

    now_utc = datetime.now(timezone.utc)
    heartbeat_timeout = float(os.getenv("SMARTLAB_HEARTBEAT_TIMEOUT", "30.0"))
    last_seen = device.last_seen_at
    if last_seen is not None and last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    is_online = (last_seen is not None) and ((now_utc - last_seen).total_seconds() <= heartbeat_timeout)

    if not is_online:
        return {
            "state": "OFFLINE",
            "decision": "NO_ACTION",
            "reason": "OFFLINE_TIMEOUT" if last_seen is not None else "OFFLINE_NO_CONTACT",
            "policy_id": None,
            "policy_version": None,
            "timestamp": last_seen,
        }
    event = db.query(DecisionEvent).filter_by(device_id=device_id).order_by(DecisionEvent.recorded_at.desc()).first()
    if event is not None:
        return {
            "state": event.state,
            "decision": event.decision,
            "reason": event.reason,
            "policy_id": event.policy_id,
            "policy_version": event.policy_version,
            "timestamp": event.recorded_at,
        }

    from ..services.intelligence import (
        WorkstationIntelligenceEngine,
        get_latest_activity,
        select_latest_fresh_activity,
    )
    from ..models.models import PCTelemetry, ApplicationUsage

    telemetry = db.query(PCTelemetry).filter_by(device_id=device.device_id).order_by(PCTelemetry.collected_at.desc()).first()
    activity = select_latest_fresh_activity(db, device.device_id, now_utc) or get_latest_activity(db, device.device_id)
    application = db.query(ApplicationUsage).filter_by(device_id=device.device_id).order_by(ApplicationUsage.started_at.desc()).first()
    override = (
        db.query(WorkstationOverride)
        .filter(
            WorkstationOverride.device_id == device.device_id,
            WorkstationOverride.status == "ACTIVE",
            WorkstationOverride.started_at <= now_utc,
            WorkstationOverride.expires_at > now_utc,
        )
        .order_by(WorkstationOverride.expires_at.desc())
        .first()
    )
    policy = select_active_monitoring_policy(db, device, now_utc)
    schedule = db.query(LabSchedule).filter_by(lab_id=device.lab_id, enabled=True).first() if device.lab_id else None

    engine = WorkstationIntelligenceEngine()
    intel = engine.evaluate(
        device=device,
        telemetry=telemetry,
        activity=activity,
        application=application,
        override=override,
        policy=policy,
        schedule=schedule,
        now=now_utc,
    )
    return {
        "state": intel.state,
        "decision": intel.decision,
        "reason": intel.reason,
        "explanation": intel.explanation,
        "policy_id": intel.policy_id,
        "policy_version": intel.policy_version,
        "timestamp": intel.last_evaluated_at,
        "intelligence": intel.as_dict(),
    }


@router.get("/devices/{device_id}/decisions")
def list_decisions(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    device = _device(db, device_id)
    _authorize_resource(db, _session, _device_lab(device), "DECISION", device_id)
    return (
        db.query(DecisionEvent)
        .filter_by(device_id=device_id)
        .order_by(DecisionEvent.recorded_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
