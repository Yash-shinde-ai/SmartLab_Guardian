from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.database import commit_with_rollback
from ..models.models import AdminLabAssignment, DecisionEvent, Device, Lab, LabSchedule, MonitoringPolicy, WorkstationOverride
from ..schemas.decision import DecisionCreate, OverrideCreate, OverrideResponse, PolicyCreate, ScheduleCreate, ScheduleResponse, _as_utc
from ..services.device_sessions import resolve_device_session_id
from ..services.device_auth import require_device, require_device_for_id
from ..core.database import get_db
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


@router.post("/labs/{lab_id}/schedules", response_model=ScheduleResponse)
def create_schedule(lab_id: str, payload: ScheduleCreate, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    if payload.lab_id != lab_id:
        raise HTTPException(status_code=400, detail="Lab path and payload do not match")
    if db.get(Lab, lab_id) is None:
        raise HTTPException(status_code=404, detail="Laboratory not found")
    _authorize_resource(db, _session, lab_id, "SCHEDULE", lab_id)
    schedule = LabSchedule(schedule_id=str(uuid4()), **payload.model_dump())
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


@router.get("/labs/{lab_id}/schedules", response_model=list[ScheduleResponse])
def list_schedules(
    lab_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    if db.get(Lab, lab_id) is None:
        raise HTTPException(status_code=404, detail="Laboratory not found")
    _authorize_resource(db, _session, lab_id, "SCHEDULE", lab_id)
    return (
        db.query(LabSchedule)
        .filter_by(lab_id=lab_id)
        .order_by(LabSchedule.schedule_id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.put("/schedules/{schedule_id}", response_model=ScheduleResponse)
def update_schedule(schedule_id: str, payload: ScheduleCreate, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    schedule = db.get(LabSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(status_code=404, detail="Schedule not found")
    _authorize_resource(db, _session, schedule.lab_id, "SCHEDULE", schedule_id)
    if payload.lab_id != schedule.lab_id:
        raise HTTPException(status_code=403, detail="Schedule laboratory cannot be changed")
    for key, value in payload.model_dump().items():
        setattr(schedule, key, value)
    db.commit()
    db.refresh(schedule)
    return schedule


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    schedule = db.get(LabSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(status_code=404, detail="Schedule not found")
    _authorize_resource(db, _session, schedule.lab_id, "SCHEDULE", schedule_id)
    db.delete(schedule)
    db.commit()
    return {"status": "deleted"}


@router.post("/policies", response_model=dict)
def create_policy(payload: PolicyCreate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN"))):
    lab_id = payload.lab_id
    if lab_id is None:
        device = db.get(Device, session.device_id) if session.device_id else None
        lab_id = _device_lab(device) if device else None
    if lab_id is None or db.get(Lab, lab_id) is None:
        raise HTTPException(status_code=400, detail="A valid laboratory is required")
    _authorize_resource(db, session, lab_id, "POLICY", payload.policy_name)
    latest = db.query(MonitoringPolicy).filter_by(policy_name=payload.policy_name, lab_id=lab_id).order_by(MonitoringPolicy.version.desc()).first()
    policy = MonitoringPolicy(
        policy_id=str(uuid4()),
        version=(latest.version + 1) if latest else 1,
        created_by=session.admin_id,
        protected_workloads=",".join(sorted(set(payload.protected_workloads))),
        lab_id=lab_id,
        **{key: value for key, value in payload.model_dump().items() if key not in {"protected_workloads", "lab_id"}},
    )
    db.add(policy)
    db.commit()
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
    previous.effective_until = payload.effective_from
    latest = db.query(MonitoringPolicy).filter_by(policy_name=previous.policy_name, lab_id=previous.lab_id).order_by(MonitoringPolicy.version.desc()).first()
    policy = MonitoringPolicy(
        policy_id=str(uuid4()),
        version=(latest.version + 1) if latest else previous.version + 1,
        created_by=session.admin_id,
        protected_workloads=",".join(sorted(set(payload.protected_workloads))),
        lab_id=previous.lab_id,
        **{key: value for key, value in payload.model_dump().items() if key not in {"protected_workloads", "lab_id"}},
    )
    db.add(policy)
    db.commit()
    return {"policy_id": policy.policy_id, "version": policy.version}


@router.get("/policies")
def list_policies(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    query = db.query(MonitoringPolicy)
    if _session.role != "SUPER_ADMIN":
        lab_ids = [assignment.lab_id for assignment in db.query(AdminLabAssignment).filter_by(admin_id=_session.admin_id, active=True)]
        query = query.filter(MonitoringPolicy.lab_id.in_(lab_ids))
    return (
        query.order_by(MonitoringPolicy.policy_name, MonitoringPolicy.version.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.post("/devices/{device_id}/overrides", response_model=OverrideResponse)
def create_override(device_id: str, payload: OverrideCreate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    device = _device(db, device_id)
    _authorize_resource(db, session, _device_lab(device), "DEVICE", device_id)
    now = datetime.now(timezone.utc)
    if payload.expires_at <= now:
        raise HTTPException(status_code=400, detail="Override must expire in the future")
    override = WorkstationOverride(override_id=str(uuid4()), device_id=device_id, admin_session_id=session.admin_session_id, reason=payload.reason, started_at=now, expires_at=payload.expires_at, status="ACTIVE")
    db.add(override)
    db.commit()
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


@router.delete("/overrides/{override_id}")
def cancel_override(override_id: str, db: Session = Depends(get_db), _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    override = db.get(WorkstationOverride, override_id)
    if override is None:
        raise HTTPException(status_code=404, detail="Override not found")
    device = _device(db, override.device_id)
    _authorize_resource(db, _session, _device_lab(device), "OVERRIDE", override_id)
    override.status = "CANCELLED"
    db.commit()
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
    override = db.query(WorkstationOverride).filter_by(device_id=device.device_id, status="ACTIVE").first()
    policy = db.query(MonitoringPolicy).filter(
        (MonitoringPolicy.lab_id == device.lab_id) | (MonitoringPolicy.lab_id.is_(None)),
        MonitoringPolicy.enabled.is_(True)
    ).order_by(MonitoringPolicy.version.desc()).first()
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