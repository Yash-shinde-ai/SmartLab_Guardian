"""Unified SmartLab Guardian Copilot API (/api/v1/assistant/*)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session

from ..core.database import get_db as _core_get_db
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    Alert,
    ApplicationUsage,
    CopilotConversation,
    CopilotMessage,
    DecisionEvent,
    Device,
    DeviceSession,
    Lab,
    LabSchedule,
    MaintenanceRecord,
    MonitoringPolicy,
    RestrictedApplication,
    RosterEntry,
    SecurityEvent,
    ShutdownEvent,
    WebActivity,
    WorkstationOverride,
    WorkstationSecurityEvent,
    WorkstationStateHistory,
)
from ..services.maintenance import MaintenanceService
from ..services.rag.orchestrator import get_rag_orchestrator
from .admin_overview import overview
from .auth import require_roles
from .intelligence import DEFAULT_MODEL, GEMINI_URL

router = APIRouter(prefix="/api/v1/assistant")


def get_db():
    yield from _core_get_db()


STAFF_ROLES = ("SUPER_ADMIN", "LAB_ADMIN", "FACULTY", "LAB_ASSISTANT", "SUBJECT_TEACHER")
MANAGE_ROLES = {"SUPER_ADMIN", "LAB_ADMIN"}
OPERATIONAL_ROLES = {"SUPER_ADMIN", "LAB_ADMIN", "FACULTY"}

# Canonical Copilot navigation targets alongside compatibility entries.
PAGES = {
    "/dashboard": "Dashboard: fleet totals, online/offline workstations and recent check-ins",
    "/copilot": "Copilot: unified live lab intelligence, documentation Q&A, and chat history",
    "/assistant": "Copilot: unified live lab intelligence, documentation Q&A, and chat history",
    "/labs": "Labs & Command Center: labs, online counts, interactive seat map, messaging, screen lock, Exam Mode, and webcam vision",
    "/computers": "Workstations: register, enroll, search, filter and inspect PCs with live CPU/memory/disk",
    "/activity": "Monitoring & Activity: AI decisions, application sessions, browser activity and presence diagnostics",
    "/alerts": "Security & Alerts: acknowledged/resolved alert queue, security events, and attributed activity",
    "/security-activity": "Security & Activity: practical session activity attribution and restricted app alerts",
    "/schedules": "Schedules & Subjects: practical timetables per lab with subject, batch and teacher context",
    "/attendance": "Attendance: present, late and absent students from Windows sign-ins, class lists and CSV export",
    "/help-queue": "Help Queue: students who pressed Raise hand on their PC, oldest first, with acknowledge and resolve",
    "/policies": "Policies & App Control: idle shutdown rules, protected work, enforcement and restricted applications",
    "/overrides": "Overrides & Shutdown: keep workstations switched on temporarily and review/cancel pending shutdowns",
    "/reports": "Reports & Energy: operational reports, CSV exports and energy analytics",
    "/maintenance": "Maintenance: workstation service history, open issues and repair tracking",
    "/system-health": "System Health: API, database and live connection status",
    "/users": "Users (super admin only): accounts, roles and lab access",
    "/audit-logs": "Audit Logs: authorization history",
    "/settings": "Settings: your session details and preferences",
    # Compatibility paths redirected seamlessly by dashboard router
    "/intelligence": "Monitoring & Activity: AI decisions and safety explanations",
    "/energy-analytics": "Reports & Energy: modeled energy savings and consumption analytics",
    "/security-events": "Security & Alerts: Windows sign-ins, concurrent logins and restricted app or website history",
    "/restricted-applications": "Policies & App Control: restricted application blocklists",
    "/subjects-batches": "Schedules & Subjects: subject and batch assignments",
    "/shutdown": "Overrides & Shutdown: shutdown history and pending cancellation",
    "/presence-diagnostics": "Monitoring & Activity: webcam presence detector diagnostics",
    "/command-center": "Labs & Command Center: broadcast messages, lock screens and Exam Mode",
    "/vision": "Labs & Command Center: webcam seat presence and occupancy checks",
    "/lab-assistant": "Help Queue: practical supervision, workstation telemetry, and help triage",
}


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)
    page: str = Field(default="/copilot", max_length=100)


class ConversationCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class Action(BaseModel):
    type: Literal["navigate", "create_override", "cancel_shutdown"]
    label: str = Field(max_length=120)
    path: str | None = None
    device_id: str | None = None
    minutes: int | None = None
    reason: str | None = None


class ChatReply(BaseModel):
    reply: str
    actions: list[Action] = []
    source: Literal["gemini", "built-in", "live-data", "rag"]


def _serialize_message(msg: CopilotMessage) -> dict[str, object]:
    return {
        "message_id": msg.message_id,
        "conversation_id": msg.conversation_id,
        "sequence_index": msg.sequence_index,
        "role": msg.role,
        "content": msg.content,
        "source": msg.source,
        "actions": list(msg.actions_json or []),
        "sources": list(msg.sources_json or []),
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    }


def _serialize_conversation(
    conv: CopilotConversation,
    *,
    include_messages: bool = False,
    message_count: int | None = None,
    last_message_preview: str | None = None,
) -> dict[str, object]:
    data: dict[str, object] = {
        "conversation_id": conv.conversation_id,
        "title": conv.title,
        "created_at": conv.created_at.isoformat() if conv.created_at else None,
        "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
    }
    if include_messages:
        ordered = sorted(conv.messages, key=lambda m: (m.sequence_index, m.created_at or datetime.min.replace(tzinfo=timezone.utc)))
        data["messages"] = [_serialize_message(m) for m in ordered]
        data["message_count"] = len(ordered)
        data["last_message_preview"] = ordered[-1].content[:140] if ordered else None
    else:
        data["message_count"] = message_count if message_count is not None else 0
        data["last_message_preview"] = last_message_preview
    return data


def _derive_title(text: str) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= 72:
        return clean or "New conversation"
    return clean[:69].rstrip() + "..."


def _get_owned_conversation(db: Session, conversation_id: str, admin_id: str) -> CopilotConversation:
    conv = db.get(CopilotConversation, conversation_id)
    if conv is None or conv.admin_id != admin_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@router.get("/status")
def assistant_status(
    _session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> dict[str, object]:
    orchestrator = get_rag_orchestrator()
    status = orchestrator.status()
    return {
        "enabled": status["enabled"],
        "ready": status["ready"],
        "documents_indexed": status["document_count"],
        "chunks_indexed": status["chunk_count"],
        "embedding_provider_configured": status["embedding_provider_configured"],
        "llm_provider_configured": status["llm_provider_configured"],
        "provider_status": status.get("provider_status", "available"),
        "vector_store": status["vector_store"],
    }


@router.get("/conversations")
def list_conversations(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    session: AdminSession = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    conversations = db.scalars(
        select(CopilotConversation)
        .where(CopilotConversation.admin_id == session.admin_id)
        .order_by(CopilotConversation.updated_at.desc(), CopilotConversation.created_at.desc())
        .limit(limit)
    ).all()
    if not conversations:
        return []

    conv_ids = [c.conversation_id for c in conversations]
    all_msgs = db.scalars(
        select(CopilotMessage)
        .where(CopilotMessage.conversation_id.in_(conv_ids))
        .order_by(CopilotMessage.sequence_index.asc(), CopilotMessage.created_at.asc())
    ).all()
    by_conv: dict[str, list[CopilotMessage]] = {}
    for m in all_msgs:
        by_conv.setdefault(m.conversation_id, []).append(m)

    needle = q.strip().casefold()
    results: list[dict[str, object]] = []
    for conv in conversations:
        msgs = by_conv.get(conv.conversation_id, [])
        if needle:
            title_match = needle in conv.title.casefold()
            msg_match = any(needle in m.content.casefold() for m in msgs)
            if not title_match and not msg_match:
                continue
        preview = msgs[-1].content[:140] if msgs else None
        results.append(
            _serialize_conversation(
                conv,
                include_messages=False,
                message_count=len(msgs),
                last_message_preview=preview,
            )
        )
    return results


@router.post("/conversations", status_code=201)
def create_conversation(
    payload: ConversationCreateRequest | None = Body(default=None),
    session: AdminSession = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    raw_title = payload.title.strip() if payload and payload.title else ""
    now = datetime.now(timezone.utc)
    conv = CopilotConversation(
        conversation_id=str(uuid4()),
        admin_id=session.admin_id,
        title=raw_title[:200] if raw_title else "New conversation",
        created_at=now,
        updated_at=now,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _serialize_conversation(conv, include_messages=True)


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: str,
    session: AdminSession = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    conv = _get_owned_conversation(db, conversation_id, session.admin_id)
    return _serialize_conversation(conv, include_messages=True)


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: str,
    payload: ConversationRenameRequest,
    session: AdminSession = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    conv = _get_owned_conversation(db, conversation_id, session.admin_id)
    clean_title = payload.title.strip()
    if not clean_title:
        raise HTTPException(status_code=422, detail="Conversation title must not be empty")
    conv.title = clean_title[:200]
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(conv)
    return _serialize_conversation(conv, include_messages=True)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    session: AdminSession = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    conv = _get_owned_conversation(db, conversation_id, session.admin_id)
    db.delete(conv)
    db.commit()
    return {"deleted": True, "conversation_id": conversation_id}


def _assigned_lab_ids(db: Session, session: AdminSession) -> list[str]:
    if session.role == "SUPER_ADMIN":
        return db.scalars(select(Lab.lab_id)).all()
    return db.scalars(
        select(AdminLabAssignment.lab_id).where(
            AdminLabAssignment.admin_id == session.admin_id,
            AdminLabAssignment.active == true(),
        )
    ).all()


def context_for(db: Session, session: AdminSession) -> dict:
    if session.role in OPERATIONAL_ROLES:
        snapshot = overview(db, session)
        devices = snapshot["devices"]
        labs_list = snapshot["labs"]
        counts = snapshot["counts"]
        alerts = snapshot["alerts"]
        help_queue = snapshot.get("help_queue", [])
    else:
        # Scoped read for non-operational roles (LAB_ASSISTANT / SUBJECT_TEACHER) without calling admin overview
        lab_ids = _assigned_lab_ids(db, session)
        labs_rows = db.scalars(select(Lab).where(Lab.lab_id.in_(lab_ids))).all() if lab_ids else []
        labs_list = [{"lab_id": row.lab_id, "name": row.name, "exam_mode": row.exam_mode} for row in labs_rows]
        lab_names = [row.name for row in labs_rows]
        dev_rows = (
            db.scalars(
                select(Device).where(
                    Device.device_id != "WEB_DASHBOARD",
                    Device.decommissioned_at.is_(None),
                    or_(Device.lab_id.in_(lab_ids), Device.lab_name.in_(lab_ids + lab_names)),
                )
            ).all()
            if lab_ids
            else []
        )
        now = datetime.now(timezone.utc)
        devices = []
        for d in dev_rows:
            last_seen = d.last_seen_at.replace(tzinfo=timezone.utc) if d.last_seen_at and d.last_seen_at.tzinfo is None else d.last_seen_at
            online = bool(last_seen and (now - last_seen) <= timedelta(seconds=60))
            devices.append(
                {
                    "device_id": d.device_id,
                    "pc_number": d.pc_number,
                    "lab_id": d.lab_id,
                    "lab_name": d.lab_name,
                    "online": online,
                    "last_seen_at": last_seen.isoformat() if last_seen else None,
                    "latest_telemetry": None,
                }
            )
        online_ct = sum(1 for d in devices if d["online"])
        counts = {"registered": len(devices), "online": online_ct, "offline": len(devices) - online_ct}
        alerts = []
        help_queue = []

    lab_ids = [lab["lab_id"] for lab in labs_list]
    device_id_list = [d["device_id"] for d in devices]
    dev_by_id = {d["device_id"]: d for d in devices}
    since = datetime.now(timezone.utc) - timedelta(hours=24)

    security_counts = (
        dict(
            db.execute(
                select(WorkstationSecurityEvent.kind, func.count())
                .join(Device, Device.device_id == WorkstationSecurityEvent.device_id)
                .where(
                    WorkstationSecurityEvent.recorded_at >= since,
                    func.coalesce(Device.lab_id, Device.lab_name).in_(lab_ids)
                    if session.role != "SUPER_ADMIN"
                    else true(),
                )
                .group_by(WorkstationSecurityEvent.kind)
            ).all()
        )
        if (session.role == "SUPER_ADMIN" or lab_ids)
        else {}
    )

    busiest = sorted(
        (d for d in devices if d["online"] and d.get("latest_telemetry")),
        key=lambda d: d["latest_telemetry"]["cpu_percent"],
        reverse=True,
    )[:5]

    all_devices_summary = [
        {
            "pc": d["pc_number"],
            "device_id": d["device_id"],
            "lab_id": d["lab_id"],
            "lab": d["lab_name"],
            "online": bool(d["online"]),
            "idle_seconds": int(d["latest_activity"]["idle_seconds"])
            if d.get("latest_activity") and d["latest_activity"].get("idle_seconds") is not None
            else None,
            "cpu": d["latest_telemetry"]["cpu_percent"] if d.get("latest_telemetry") else None,
            "memory": d["latest_telemetry"]["memory_percent"] if d.get("latest_telemetry") else None,
        }
        for d in devices
    ]

    idle_workstations = [
        {
            "pc": item["pc"],
            "lab": item["lab"],
            "idle_seconds": item["idle_seconds"],
        }
        for item in all_devices_summary
        if item["online"] and item["idle_seconds"] is not None and item["idle_seconds"] >= 60
    ]

    online_workstations = [
        {
            "pc": item["pc"],
            "device_id": item["device_id"],
            "lab": item["lab"],
            "cpu": item["cpu"],
            "memory": item["memory"],
        }
        for item in all_devices_summary
        if item["online"]
    ]

    labs_summary = []
    for lab in labs_list:
        lab_devs = [d for d in devices if d["lab_id"] == lab["lab_id"]]
        labs_summary.append(
            {
                "lab_id": lab["lab_id"],
                "name": lab["name"],
                "online": sum(1 for d in lab_devs if d["online"]),
                "total": len(lab_devs),
                "exam_mode": bool(lab.get("exam_mode")),
            }
        )

    now_utc = datetime.now(timezone.utc)
    today_date = now_utc.date()
    today_start = datetime(today_date.year, today_date.month, today_date.day, tzinfo=timezone.utc)
    today_weekday = today_date.weekday()
    now_local_time = datetime.now().time()
    today_schedules: list[dict[str, object]] = []
    if session.role in {*OPERATIONAL_ROLES, "SUBJECT_TEACHER"} and (session.role == "SUPER_ADMIN" or lab_ids):
        sched_rows = db.scalars(
            select(LabSchedule)
            .where(
                LabSchedule.enabled == true(),
                LabSchedule.lab_id.in_(lab_ids) if session.role != "SUPER_ADMIN" else true(),
                or_(
                    LabSchedule.schedule_date == today_date,
                    LabSchedule.weekday == today_weekday,
                    (LabSchedule.schedule_date.is_(None) & LabSchedule.weekday.is_(None)),
                ),
            )
            .order_by(LabSchedule.start_time.asc())
            .limit(15)
        ).all()
        for row in sched_rows:
            roster_count = db.scalar(select(func.count()).where(RosterEntry.schedule_id == row.schedule_id)) or 0
            currently_running = bool(row.start_time <= now_local_time <= row.end_time)
            today_schedules.append(
                {
                    "schedule_id": row.schedule_id,
                    "schedule_name": row.schedule_name,
                    "lab_id": row.lab_id,
                    "start_time": str(row.start_time)[:5],
                    "end_time": str(row.end_time)[:5],
                    "currently_active": currently_running,
                    "subject": getattr(row.context, "subject_name", None) if row.context else None,
                    "batch": getattr(row.context, "batch_name", None) if row.context else None,
                    "roster_size": roster_count,
                }
            )

    today_alerts: list[dict[str, object]] = []
    today_activity_summary: dict[str, object] = {
        "app_sessions": 0,
        "top_apps": [],
        "web_events": 0,
        "device_sessions": 0,
    }
    if session.role in OPERATIONAL_ROLES and (session.role == "SUPER_ADMIN" or lab_ids):
        alert_rows = db.scalars(
            select(Alert)
            .where(
                Alert.created_at >= today_start,
                or_(Alert.lab_id.in_(lab_ids), Alert.device_id.in_(device_id_list))
                if session.role != "SUPER_ADMIN"
                else true(),
            )
            .order_by(Alert.created_at.desc())
            .limit(15)
        ).all()
        for al in alert_rows:
            pc_lbl = dev_by_id.get(al.device_id or "", {}).get("pc_number", al.device_id or "System")
            today_alerts.append(
                {
                    "pc": pc_lbl,
                    "severity": al.severity,
                    "title": al.title,
                    "detail": al.description,
                    "status": al.status,
                }
            )
    if device_id_list:
        app_rows = db.execute(
            select(ApplicationUsage.process_name, func.count())
            .where(ApplicationUsage.device_id.in_(device_id_list), ApplicationUsage.started_at >= today_start)
            .group_by(ApplicationUsage.process_name)
            .order_by(func.count().desc())
            .limit(5)
        ).all()
        total_apps = db.scalar(
            select(func.count()).where(ApplicationUsage.device_id.in_(device_id_list), ApplicationUsage.started_at >= today_start)
        ) or 0
        total_web = db.scalar(
            select(func.count()).where(WebActivity.device_id.in_(device_id_list), WebActivity.timestamp >= today_start)
        ) or 0
        total_sessions = db.scalar(
            select(func.count()).where(DeviceSession.device_id.in_(device_id_list), DeviceSession.started_at >= today_start)
        ) or 0
        today_activity_summary = {
            "app_sessions": int(total_apps),
            "top_apps": [{"name": proc, "count": int(cnt)} for proc, cnt in app_rows],
            "web_events": int(total_web),
            "device_sessions": int(total_sessions),
        }

    active_overrides: list[dict[str, object]] = []
    open_maintenance: list[dict[str, object]] = []
    pending_shutdowns: list[dict[str, object]] = []
    if device_id_list and session.role in OPERATIONAL_ROLES:
        override_rows = db.scalars(
            select(WorkstationOverride)
            .where(
                WorkstationOverride.device_id.in_(device_id_list),
                WorkstationOverride.status == "ACTIVE",
                WorkstationOverride.expires_at > now_utc,
            )
            .limit(15)
        ).all()
        active_overrides = [
            {
                "pc": dev_by_id.get(row.device_id, {}).get("pc_number", row.device_id),
                "reason": row.reason,
                "expires_at": row.expires_at.isoformat(),
            }
            for row in override_rows
        ]

        maint_rows = db.scalars(
            select(MaintenanceRecord)
            .where(
                MaintenanceRecord.device_id.in_(device_id_list),
                func.upper(MaintenanceRecord.resolution_status).in_(["OPEN", "IN_PROGRESS", "ESCALATED"]),
            )
            .order_by(MaintenanceRecord.maintenance_date.desc())
            .limit(15)
        ).all()
        open_maintenance = [
            {
                "pc": dev_by_id.get(row.device_id, {}).get("pc_number", row.device_id),
                "status": row.resolution_status,
                "issue": row.issue_description,
            }
            for row in maint_rows
        ]

        shut_rows = db.scalars(
            select(ShutdownEvent)
            .where(
                ShutdownEvent.device_id.in_(device_id_list),
                func.upper(ShutdownEvent.status).in_(["CANDIDATE", "WARNING", "COUNTDOWN"]),
            )
            .order_by(ShutdownEvent.created_at.desc())
            .limit(10)
        ).all()
        pending_shutdowns = [
            {
                "pc": dev_by_id.get(row.device_id, {}).get("pc_number", row.device_id),
                "status": row.status,
                "reason": row.reason,
            }
            for row in shut_rows
        ]

    policies_count = 0
    restricted_apps_count = 0
    if session.role in OPERATIONAL_ROLES and (session.role == "SUPER_ADMIN" or lab_ids):
        policies_count = (
            db.scalar(
                select(func.count()).where(
                    MonitoringPolicy.enabled == true(),
                    or_(MonitoringPolicy.lab_id.in_(lab_ids), MonitoringPolicy.lab_id.is_(None))
                    if session.role != "SUPER_ADMIN"
                    else true(),
                )
            )
            or 0
        )
        if session.role in MANAGE_ROLES:
            restricted_apps_count = (
                db.scalar(
                    select(func.count()).where(
                        RestrictedApplication.enabled == true(),
                        or_(RestrictedApplication.lab_id.in_(lab_ids), RestrictedApplication.lab_id.is_(None))
                        if session.role != "SUPER_ADMIN"
                        else true(),
                    )
                )
                or 0
            )

    return {
        "role": session.role,
        "counts": counts,
        "labs": [lab["name"] for lab in labs_list],
        "labs_summary": labs_summary,
        "all_devices": all_devices_summary[:200],
        "online_workstations": online_workstations[:50],
        "offline_workstations": [d["pc_number"] for d in devices if not d["online"]][:30],
        "idle_workstations": idle_workstations[:30],
        "busiest_workstations": [
            {
                "device_id": d["device_id"],
                "pc": d["pc_number"],
                "cpu": d["latest_telemetry"]["cpu_percent"],
                "memory": d["latest_telemetry"]["memory_percent"],
                "disk": d["latest_telemetry"]["disk_percent"],
            }
            for d in busiest
        ],
        "workstation_ids": {d["pc_number"]: d["device_id"] for d in devices[:200]},
        "alerts_last_15_min": [{"pc": a["pc_number"], "detail": a["detail"]} for a in alerts[:10]],
        "today_alerts": today_alerts,
        "today_activity": today_activity_summary,
        "security_events_last_24h": security_counts,
        "hands_raised": [
            {"pc": h["pc_number"], "lab": h["lab_name"], "status": h["status"], "message": h["message"]}
            for h in help_queue[:10]
        ],
        "labs_in_exam_mode": [lab["name"] for lab in labs_list if lab.get("exam_mode")],
        "today_schedules": today_schedules,
        "active_overrides": active_overrides,
        "open_maintenance": open_maintenance,
        "pending_shutdowns": pending_shutdowns,
        "policies_count": policies_count,
        "restricted_apps_count": restricted_apps_count,
    }


def page_allowed(path: str, role: str) -> bool:
    base = path.split("?")[0]
    if base not in PAGES:
        return False
    if base == "/users":
        return role == "SUPER_ADMIN"
    if base in {"/restricted-applications", "/security-events"}:
        return role in MANAGE_ROLES
    if role == "LAB_ASSISTANT":
        return base in {"/lab-assistant", "/help-queue", "/security-activity", "/copilot", "/assistant"}
    if role == "SUBJECT_TEACHER":
        return base in {"/security-activity", "/schedules", "/subjects-batches", "/attendance", "/copilot", "/assistant"}
    if role not in {*MANAGE_ROLES, "FACULTY"}:
        return False
    return True


def valid_actions(actions: list, session: AdminSession, device_ids: set[str]) -> list[Action]:
    accepted: list[Action] = []
    for raw in actions[:3]:
        try:
            action = Action.model_validate(raw)
        except ValueError:
            continue
        if action.type == "navigate":
            path = action.path or ""
            if not page_allowed(path, session.role):
                continue
        elif action.device_id not in device_ids:
            continue
        elif action.type == "create_override":
            if session.role not in {*MANAGE_ROLES, "FACULTY"}:
                continue
            action.minutes = min(max(action.minutes or 60, 15), 1440)
            action.reason = (action.reason or "Requested through Copilot")[:200]
        elif action.type == "cancel_shutdown":
            if session.role not in MANAGE_ROLES:
                continue
            action.reason = (action.reason or "Cancelled through Copilot")[:100]
        accepted.append(action)
    return accepted


def _pick_navigation_action(text: str, session: AdminSession) -> list[Action]:
    keywords = [
        (("hand", "help request", "needs help", "queue", "waiting student"), "/help-queue", "Open Help Queue"),
        (("attendance", "present", "absent", "late", "roster", "class list"), "/attendance", "Open Attendance"),
        (("exam", "message", "announce", "lock screen", "lock the", "broadcast", "command"), "/labs?tab=command", "Open Command Center"),
        (("camera", "webcam", "vision", "occupied", "seat empty"), "/labs?tab=vision", "Open Webcam Vision"),
        (("enrol", "enroll", "new pc", "add pc", "credential", "token", "decommission"), "/computers", "Open Workstations"),
        (("maintenance", "repair", "service history"), "/maintenance", "Open Maintenance"),
        (("presence diagnostics", "detector latency", "blazepose"), "/activity?tab=presence", "Open Presence Diagnostics"),
        (("offline", "online", "not reporting"), "/computers", "Open Workstations"),
        (("login", "logon", "sign in", "signed in", "intruder", "restricted", "blocked", "violation"), "/alerts", "Open Alerts"),
        (("alert", "security"), "/alerts", "Open Security & Alerts"),
        (("schedule", "timetable", "class", "subject", "batch"), "/schedules", "Open Schedules & Subjects"),
        (("policy", "policies", "rule", "restrict", "block"), "/policies", "Open Policies"),
        (("keep on", "override", "render", "stay on"), "/overrides", "Open Overrides"),
        (("shutdown", "shut down", "power off"), "/overrides?tab=shutdown", "Open Shutdown Queue"),
        (("energy", "power", "kwh"), "/reports?tab=energy", "Open Energy Analytics"),
        (("report", "export", "csv", "download"), "/reports", "Open Reports & Energy"),
        (("health", "database", "server", "status"), "/system-health", "Open System Health"),
        (("user", "account", "role", "password"), "/users", "Open Users"),
        (("audit", "log"), "/audit-logs", "Open Audit Logs"),
        (("activity", "application", "app usage"), "/activity?tab=activity", "Open Workstation Activity"),
        (("summary", "gemini", "intelligence", "decision"), "/activity?tab=decisions", "Open AI Decisions"),
    ]
    for words, path, label in keywords:
        if any(word in text for word in words) and page_allowed(path, session.role):
            return [Action(type="navigate", path=path, label=label)]
    return []


def _extract_workstation_id(text: str, ctx: dict) -> str | None:
    workstation_ids: dict[str, str] = ctx.get("workstation_ids", {})
    normalized_lookup: dict[str, str] = {}
    for pc, dev_id in workstation_ids.items():
        normalized_lookup[pc.casefold()] = dev_id
        normalized_lookup[dev_id.casefold()] = dev_id
    for token in re.findall(r"[a-z0-9][a-z0-9_-]*", text.casefold()):
        if token in normalized_lookup:
            return normalized_lookup[token]
    return None


def _resolve_followup(question: str, history: list[ChatMessage], ctx: dict) -> tuple[str, str | None]:
    """Resolve short follow-up questions against earlier turns inside the same conversation."""
    prev_user_turns = [m.content for m in history if m.role == "user"]
    prev_all = [m.content for m in history]
    combined_prev = " ".join(prev_all[-4:])
    explicit_dev = _extract_workstation_id(question, ctx) or _extract_workstation_id(combined_prev, ctx)

    q_lower = question.casefold().strip()
    is_short_followup = (
        len(q_lower.split()) <= 7
        or any(
            phrase in q_lower
            for phrase in ("what about", "how about", "and offline", "those", "them", "its ", "it ", "that one", "more details", "explain more")
        )
    )
    if is_short_followup and prev_user_turns:
        last_topic = prev_user_turns[-1]
        if any(w in q_lower for w in ("offline", "online", "maintenance", "repair", "alert", "schedule", "shutdown", "override")):
            return f"{question} (context: {last_topic})", explicit_dev
        return f"{last_topic} — follow-up: {question}", explicit_dev
    return question, explicit_dev


def _is_live_operational_query(question: str, resolved_question: str, ctx: dict) -> bool:
    combined = f"{question} {resolved_question}".casefold()
    # Explicitly architecture/doc questions stay doc-grounded unless asking for current state/counts
    if re.match(r"^(?:how\s+(?:does|do|to)|what\s+is|explain|describe)\b", question.casefold().strip()) and not any(
        w in combined for w in ("right now", "currently", "today", "online now", "offline now", "active override", "pending shutdown", "maintenance record")
    ):
        if not _extract_workstation_id(question, ctx) and _extract_lab_match(question, ctx) is None:
            return False

    live_signals = (
        "online", "offline", "how many pc", "how many workstation", "which pc", "which workstation",
        "show me all pc", "all pcs", "workstation status", "lab status", "active lab", "labs are currently active",
        "right now", "currently", "busiest", "heavy load", "cpu", "memory", "disk",
        "alert", "raised hand", "help queue", "waiting student", "inactive", "idle",
        "exam mode", "active override", "pending shutdown", "cancel shutdown", "scheduled for shutdown",
        "today's schedule", "today schedule", "schedule", "timetable", "class",
        "attendance", "present", "absent", "late", "summarize today", "today's workstation activity",
        "workstation activity", "maintenance", "repair", "serviced", "issue", "incident", "security event", "signed in",
        "keep ", "stay on",
    )
    return (
        any(sig in combined for sig in live_signals)
        or bool(_extract_workstation_id(question, ctx))
        or _extract_lab_match(question, ctx) is not None
    )


def _extract_lab_match(text: str, ctx: dict) -> dict[str, object] | None:
    q = text.casefold()
    best: dict[str, object] | None = None
    best_len = 0
    for item in ctx.get("labs_summary", []):
        name = str(item.get("name") or "")
        lab_id = str(item.get("lab_id") or "")
        for candidate in (name, lab_id):
            c_low = candidate.casefold().strip()
            if c_low and re.search(rf"(?<![a-z0-9]){re.escape(c_low)}(?![a-z0-9])", q):
                if len(c_low) > best_len:
                    best = item
                    best_len = len(c_low)
    return best


def _device_shutdown_explanation(
    db: Session,
    device_id: str,
    ctx: dict,
    session: AdminSession,
) -> tuple[str, list[dict[str, object]]]:
    dev_meta = next((d for d in ctx.get("all_devices", []) if d["device_id"] == device_id), None)
    pc_label = dev_meta["pc"] if dev_meta else device_id
    latest_shutdown = db.scalar(
        select(ShutdownEvent)
        .where(ShutdownEvent.device_id == device_id)
        .order_by(ShutdownEvent.created_at.desc())
        .limit(1)
    )
    latest_decision = db.scalar(
        select(DecisionEvent)
        .where(DecisionEvent.device_id == device_id)
        .order_by(DecisionEvent.recorded_at.desc())
        .limit(1)
    )
    latest_act = db.scalar(
        select(WorkstationStateHistory)
        .where(WorkstationStateHistory.device_id == device_id)
        .order_by(WorkstationStateHistory.recorded_at.desc())
        .limit(1)
    )
    now_utc = datetime.now(timezone.utc)
    active_override = db.scalar(
        select(WorkstationOverride)
        .where(
            WorkstationOverride.device_id == device_id,
            WorkstationOverride.status == "ACTIVE",
            WorkstationOverride.expires_at > now_utc,
        )
        .limit(1)
    )
    parts: list[str] = []
    if latest_shutdown and latest_shutdown.status.upper() in {"CANDIDATE", "WARNING", "COUNTDOWN"}:
        parts.append(
            f"**{pc_label}** has a `{latest_shutdown.status}` shutdown event: {latest_shutdown.reason}."
        )
    elif latest_shutdown:
        parts.append(
            f"**{pc_label}** has no active countdown right now (latest shutdown status: `{latest_shutdown.status}` — {latest_shutdown.reason})."
        )
    else:
        parts.append(f"**{pc_label}** does not have a pending shutdown event recorded.")

    if latest_decision:
        parts.append(
            f"- **Latest Decision Engine evaluation:** `{latest_decision.decision}` ({latest_decision.state}) — {latest_decision.reason}"
        )
    if latest_act and latest_act.idle_seconds is not None:
        mins = round(latest_act.idle_seconds / 60.0, 1)
        parts.append(f"- **Latest reported idle time:** {int(latest_act.idle_seconds)}s (~{mins} min)")
    if active_override:
        parts.append(
            f"- **Active override:** Keeping `{pc_label}` on until {active_override.expires_at.strftime('%H:%M UTC')} ({active_override.reason})."
        )

    proposed: list[dict[str, object]] = []
    if latest_shutdown and latest_shutdown.status.upper() in {"CANDIDATE", "WARNING", "COUNTDOWN"} and session.role in MANAGE_ROLES:
        proposed.append(
            {
                "type": "cancel_shutdown",
                "device_id": device_id,
                "reason": "Cancelled via Lab Copilot",
                "label": f"Cancel shutdown on {pc_label}",
            }
        )
    return "\n".join(parts), proposed


def _format_live_reply(
    question: str,
    resolved: str,
    mentioned_dev: str | None,
    ctx: dict,
    session: AdminSession,
    db: Session,
) -> tuple[str, list[dict[str, object]], list[Action], str]:
    q = f"{question} {resolved}".casefold()
    counts = ctx["counts"]
    actions = _pick_navigation_action(q, session)
    extra_sources: list[dict[str, object]] = []
    sections: list[str] = []

    # Maintenance check via authoritative MaintenanceService if maintenance keywords + device mentioned
    if any(w in q for w in ("maintenance", "repair", "serviced", "issue", "technician")):
        maint_ctx = MaintenanceService.assistant_context(db, f"{question} {mentioned_dev or ''}", session)
        if maint_ctx is not None:
            text_info, m_sources = maint_ctx
            if m_sources:
                sections.append(f"### Maintenance Record\n{text_info}")
                extra_sources.extend(m_sources)
            elif ctx.get("open_maintenance"):
                lines = [
                    f"- **{item['pc']}** ({item['status']}): {item['issue']}"
                    for item in ctx["open_maintenance"]
                ]
                sections.append("### Open Maintenance Issues\n" + "\n".join(lines))
            else:
                sections.append("### Maintenance\nNo open or recorded maintenance issues were found in your authorized labs.")

    # Confirmable override / shutdown requests
    if any(w in q for w in ("keep ", "stay on", "create override", "add override")) and mentioned_dev:
        actions = valid_actions(
            [
                {
                    "type": "create_override",
                    "device_id": mentioned_dev,
                    "minutes": 60,
                    "reason": "Requested in Copilot",
                    "label": f"Keep {mentioned_dev} on (60m)",
                },
                *actions,
            ],
            session,
            set(ctx["workstation_ids"].values()),
        )
        sections.append(
            f"### Workstation Override Proposal\n"
            f"Prepared a **60-minute** keep-on override for `{mentioned_dev}`. Confirm below to apply it."
        )
    elif any(w in q for w in ("cancel shutdown", "stop shutdown", "abort shutdown")) and mentioned_dev:
        if session.role in MANAGE_ROLES:
            actions = valid_actions(
                [
                    {
                        "type": "cancel_shutdown",
                        "device_id": mentioned_dev,
                        "reason": "Cancelled in Copilot",
                        "label": f"Cancel shutdown on {mentioned_dev}",
                    },
                    *actions,
                ],
                session,
                set(ctx["workstation_ids"].values()),
            )
            sections.append(
                f"### Shutdown Cancellation Proposal\n"
                f"Prepared a shutdown cancellation action for `{mentioned_dev}`. Confirm below to execute."
            )
        else:
            sections.append(
                f"### Permission Required\nYour role (`{session.role}`) cannot cancel pending shutdowns; only `LAB_ADMIN` or `SUPER_ADMIN` can confirm cancellation."
            )

    matched_lab = _extract_lab_match(f"{question} {resolved}", ctx)

    if matched_lab and any(w in q for w in ("pc", "workstation", "all", "show", "list", "status", "online", "offline")):
        lab_id = matched_lab["lab_id"]
        lab_name = matched_lab["name"]
        lab_devs = [d for d in ctx.get("all_devices", []) if d["lab_id"] == lab_id or d["lab"] == lab_name]
        if not lab_devs:
            sections.append(f"No workstations are registered in **{lab_name}** (`{lab_id}`).")
        else:
            on_ct = sum(1 for d in lab_devs if d["online"])
            dev_lines = [
                f"**{lab_name}** (`{lab_id}`): {on_ct} of {len(lab_devs)} workstations online.",
            ]
            for d in lab_devs[:25]:
                if d["online"]:
                    cpu = f"CPU {d['cpu']:.0f}%" if d.get("cpu") is not None else "online"
                    idle = f", idle {d['idle_seconds']}s" if d.get("idle_seconds") is not None and d["idle_seconds"] >= 60 else ""
                    dev_lines.append(f"- `{d['pc']}` — **Online** ({cpu}{idle})")
                else:
                    dev_lines.append(f"- `{d['pc']}` — Offline")
            sections.append("\n".join(dev_lines))
    elif any(w in q for w in ("active lab", "labs are currently active", "which labs")):
        labs_sum = ctx.get("labs_summary", [])
        active_sched_labs = {s["lab_id"] for s in ctx.get("today_schedules", []) if s.get("currently_active")}
        active_labs = [l for l in labs_sum if l["online"] > 0 or l["lab_id"] in active_sched_labs or l["exam_mode"]]
        if not labs_sum:
            sections.append("No laboratories are assigned to your scope right now.")
        elif not active_labs:
            sections.append(f"None of your {len(labs_sum)} labs have online PCs or an active practical schedule right now.")
        else:
            lines = [f"**{len(active_labs)}** of {len(labs_sum)} labs are currently active:"]
            for item in active_labs:
                flags = []
                if item["online"] > 0:
                    flags.append(f"{item['online']}/{item['total']} PCs online")
                if item["lab_id"] in active_sched_labs:
                    flags.append("scheduled session active")
                if item["exam_mode"]:
                    flags.append("Exam Mode ON")
                lines.append(f"- **{item['name']}**: {', '.join(flags)}")
            sections.append("\n".join(lines))
    elif mentioned_dev and any(w in q for w in ("shutdown", "shut down", "why is")) and "cancel" not in q:
        text_expl, extra_acts = _device_shutdown_explanation(db, mentioned_dev, ctx, session)
        sections.append(text_expl)
        if extra_acts:
            actions = valid_actions([*extra_acts, *actions], session, set(ctx["workstation_ids"].values()))
    elif any(w in q for w in ("online", "offline", "which pc", "which workstation", "how many pc", "how many workstation", "status", "busiest", "heavy load", "cpu", "memory", "disk")):
        lines = [
            f"{counts['online']} of {counts['registered']} workstations are online right now.",
        ]
        if ctx.get("online_workstations"):
            online_list = ", ".join(f"`{w['pc']}` ({w['lab']})" for w in ctx["online_workstations"][:15])
            lines.append(f"- Online: {online_list}")
        if ctx["offline_workstations"]:
            off_list = ", ".join(f"`{pc}`" for pc in ctx["offline_workstations"][:15])
            suffix = "…" if len(ctx["offline_workstations"]) > 15 else ""
            lines.append(f"- Offline ({len(ctx['offline_workstations'])}): {off_list}{suffix}")
        else:
            lines.append("- Offline: None reported offline in your scope.")
        if ctx.get("labs_summary"):
            lab_bullets = ", ".join(
                f"{item['name']} ({item['online']}/{item['total']} online)"
                for item in ctx["labs_summary"]
            )
            lines.append(f"- Labs: {lab_bullets}")
        if ctx.get("busiest_workstations") and any(w in q for w in ("busiest", "heavy load", "cpu", "load", "memory", "disk")):
            busy_lines = [
                f"  - `{b['pc']}`: CPU {b['cpu']:.1f}%, Memory {b['memory']:.0f}%, Disk {b['disk']:.0f}%"
                for b in ctx["busiest_workstations"]
            ]
            lines.append("- Highest load:\n" + "\n".join(busy_lines))
        sections.append("\n".join(lines))

    if any(w in q for w in ("inactive", "idle student", "idle pc", "idle workstation")):
        idle_list = ctx.get("idle_workstations", [])
        if idle_list:
            idle_lines = [
                f"- `{item['pc']}` ({item['lab']}): idle for {int(item['idle_seconds'])}s"
                for item in idle_list[:15]
            ]
            sections.append(f"**{len(idle_list)}** online workstation(s) currently show idle activity (>=60s):\n" + "\n".join(idle_lines))
        else:
            sections.append("No online workstations are currently reporting sustained idle activity (all online seats have recent input within 60s, or stations are offline).")

    if any(w in q for w in ("summarize today", "today's workstation activity", "workstation activity", "activity summary")):
        act = ctx.get("today_activity", {})
        top_apps = act.get("top_apps") or []
        app_str = ", ".join(f"`{a['name']}` ({a['count']})" for a in top_apps) if top_apps else "none recorded yet"
        sections.append(
            f"**Today's Workstation Activity Summary:**\n"
            f"- Online now: {counts['online']} of {counts['registered']} workstations\n"
            f"- Sessions started today: {act.get('device_sessions', 0)}\n"
            f"- Application events today: {act.get('app_sessions', 0)} (top: {app_str})\n"
            f"- Web activity events today: {act.get('web_events', 0)}"
        )

    if any(w in q for w in ("alert", "security", "incident", "signed in", "violation")):
        sec_lines: list[str] = []
        today_alerts = ctx.get("today_alerts", [])
        if ctx["alerts_last_15_min"]:
            sec_lines.append(
                f"- **Recent alerts (15 min):** {len(ctx['alerts_last_15_min'])} — "
                + "; ".join(f"`{a['pc']}` ({a['detail']})" for a in ctx["alerts_last_15_min"][:5])
            )
        elif today_alerts:
            sec_lines.append(
                f"- **Today's alerts ({len(today_alerts)}):** "
                + "; ".join(f"`{a['pc']}` [{a['severity']}] {a['title']}" for a in today_alerts[:5])
            )
        else:
            sec_lines.append("- **Today's alerts:** None recorded in your authorized scope.")
        if ctx.get("security_events_last_24h"):
            summary = ", ".join(f"{k}: {v}" for k, v in ctx["security_events_last_24h"].items())
            sec_lines.append(f"- **Last 24h security events:** {summary}")
        sections.append("\n".join(sec_lines))

    if any(w in q for w in ("hand", "help")):
        waiting = [h for h in ctx.get("hands_raised", []) if h["status"] == "OPEN"]
        if waiting:
            h_lines = [f"- `{h['pc']}` ({h['lab']}): {h['message'] or 'Help requested'}" for h in waiting]
            sections.append("**Open Student Help Requests:**\n" + "\n".join(h_lines))
        else:
            sections.append("No open student help requests right now.")

    if any(w in q for w in ("schedule", "timetable", "class", "attendance", "roster", "present", "absent")):
        if ctx.get("today_schedules"):
            sched_lines = [
                f"- `{s['start_time']}–{s['end_time']}` **{s['schedule_name']}** (Lab `{s['lab_id']}`, roster: {s['roster_size']})"
                for s in ctx["today_schedules"]
            ]
            sections.append("**Today's Practical Schedules:**\n" + "\n".join(sched_lines))
        else:
            sections.append("No enabled practical schedules match today in your authorized labs.")

    if any(w in q for w in ("override", "shutdown")) and not any(w in q for w in ("cancel", "keep ", "stay on", "why is")) and not mentioned_dev:
        ov_count = len(ctx.get("active_overrides", []))
        sh_count = len(ctx.get("pending_shutdowns", []))
        sections.append(
            f"**Power & Overrides:** {ov_count} active override(s), {sh_count} pending shutdown warning(s)."
        )

    if not sections:
        return (
            built_in_reply(question, ctx, session).reply,
            [],
            actions,
            "built-in",
        )

    if not any("workstations are online" in s for s in sections) and any(
        w in q for w in ("online", "offline", "fleet", "how many pc", "how many workstation")
    ):
        sections.insert(0, f"{counts['online']} of {counts['registered']} workstations are online right now.")

    return "\n\n".join(sections), extra_sources, actions, "built-in"


def built_in_reply(question: str, ctx: dict, session: AdminSession) -> ChatReply:
    text = question.casefold()
    counts = ctx["counts"]
    actions = _pick_navigation_action(text, session)
    lines = [f"{counts['online']} of {counts['registered']} workstations are online right now."]
    if ctx["offline_workstations"]:
        lines.append("Offline: " + ", ".join(ctx["offline_workstations"][:10]) + ("…" if len(ctx["offline_workstations"]) > 10 else "") + ".")
    if ctx.get("hands_raised"):
        waiting = [h["pc"] for h in ctx["hands_raised"] if h["status"] == "OPEN"]
        if waiting:
            lines.append(f"{len(waiting)} student{'s' if len(waiting) != 1 else ''} waiting for help: {', '.join(waiting[:6])}.")
    if ctx.get("labs_in_exam_mode"):
        lines.append("Exam Mode is on in " + ", ".join(ctx["labs_in_exam_mode"]) + ".")
    if ctx["alerts_last_15_min"]:
        lines.append(f"There are {len(ctx['alerts_last_15_min'])} security alerts in the last 15 minutes, latest on {ctx['alerts_last_15_min'][0]['pc']}.")
    if actions:
        lines.append(PAGES[actions[0].path or ""].split(": ", 1)[1].capitalize() + " are on the page below.")
    else:
        lines.append("Ask me about online PCs, schedules, attendance, security alerts, maintenance, policies, or SmartLab documentation.")
    return ChatReply(reply=" ".join(lines), actions=actions, source="built-in")


def ask_gemini(
    api_key: str,
    request: ChatRequest,
    ctx: dict,
    rag_context: str = "",
) -> dict:
    model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    conversation = "\n".join(f"{m.role.upper()}: {m.content}" for m in request.messages[-10:])
    instructions = (
        "You are Unified Copilot inside SmartLab Guardian, a school and college computer-lab platform. "
        "Format answers clearly using clean Markdown (short headings, bullets, inline `code` for PC/lab IDs). "
        "Use CONTEXT strictly for live lab facts (never invent PCs, counts, or events) and RETRIEVED_DOCS only for system documentation or policies. "
        "If live info is unavailable or empty, say so honestly. "
        "You may propose up to 3 confirmable actions: {type:'navigate', path, label}, {type:'create_override', device_id, minutes, reason, label}, "
        "{type:'cancel_shutdown', device_id, reason, label}. Use device_id values from context.workstation_ids only. Pages: "
        + json.dumps(PAGES)
        + '. Reply with JSON only: {"reply": string, "actions": [..]}.'
    )
    docs_block = f"\nRETRIEVED_DOCS:\n{rag_context}" if rag_context else ""
    response = httpx.post(
        GEMINI_URL,
        headers={"x-goog-api-key": api_key},
        timeout=25,
        json={
            "model": model,
            "store": False,
            "input": f"{instructions}\nCURRENT PAGE: {request.page}\nCONTEXT: {json.dumps(ctx)}{docs_block}\n\n{conversation}\nASSISTANT:",
            "generation_config": {"max_output_tokens": 900},
        },
    )
    response.raise_for_status()
    result = response.json()
    text = "\n".join(
        part["text"]
        for step in result["steps"]
        if step.get("type") == "model_output"
        for part in step["content"]
        if part.get("type") == "text"
    ).strip()
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return {"reply": text, "actions": []}
    data = json.loads(match.group(0))
    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        raise ValueError("unexpected assistant output")
    return data


def _run_unified_copilot(
    *,
    question: str,
    history: list[ChatMessage],
    page: str,
    ctx: dict,
    session: AdminSession,
    db: Session,
) -> dict[str, object]:
    orchestrator = get_rag_orchestrator()
    resolved_question, mentioned_dev = _resolve_followup(question, history, ctx)
    top_k = int(orchestrator.config.get("RAG_TOP_K", "5"))

    # Secrets / credentials refusal guard
    if re.search(r"\b(?:secret|secrets|password|passwd|api key|api_key|credential|credentials|launch code|bypass code|token)\b", question.lower()):
        return {
            "reply": "Knowledge evidence was insufficient to answer this question. Credentials, passwords, tokens, and API keys cannot be disclosed.",
            "answer": "Knowledge evidence was insufficient to answer this question. Credentials, passwords, tokens, and API keys cannot be disclosed.",
            "actions": [],
            "sources": [],
            "source": "rag",
            "retrieval": {"top_k": top_k},
        }

    is_live = _is_live_operational_query(question, resolved_question, ctx)
    rag_result = orchestrator.answer(resolved_question)
    rag_sources = list(rag_result.get("sources") or [])
    rag_answer = str(rag_result.get("answer") or "")
    rag_has_docs = len(rag_sources) > 0 and "knowledge evidence was insufficient" not in rag_answer.lower()

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    request_obj = ChatRequest(messages=[*history[-9:], ChatMessage(role="user", content=question)], page=page)
    if api_key:
        try:
            doc_context = rag_answer if rag_has_docs else ""
            gemini_data = ask_gemini(api_key, request_obj, ctx, rag_context=doc_context)
            raw_actions = gemini_data.get("actions") if isinstance(gemini_data.get("actions"), list) else []
            validated_actions = valid_actions(raw_actions, session, set(ctx["workstation_ids"].values()))
            reply_text = gemini_data["reply"][:4000]
            return {
                "reply": reply_text,
                "answer": reply_text,
                "actions": [a.model_dump() for a in validated_actions],
                "sources": rag_sources if not is_live or rag_has_docs else [],
                "source": "gemini",
                "retrieval": {"top_k": top_k},
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass

    if is_live:
        live_text, extra_sources, live_actions, live_source = _format_live_reply(
            question, resolved_question, mentioned_dev, ctx, session, db
        )
        wants_explanation = bool(
            re.search(r"\b(?:how\s+(?:do|to|does)|troubleshoot|explain|policy|policies)\b", question.casefold())
            and not re.match(r"^(?:why\s+is\b|how\s+many\b|how\s+much\b)", question.casefold().strip())
        )
        if wants_explanation and rag_has_docs:
            live_text = f"{live_text}\n\n---\n\n{rag_answer}"
            combined_sources = extra_sources + rag_sources
        else:
            combined_sources = extra_sources
        return {
            "reply": live_text,
            "answer": live_text,
            "actions": [a.model_dump() for a in live_actions],
            "sources": combined_sources,
            "source": live_source,
            "retrieval": {"top_k": top_k},
        }

    if rag_has_docs:
        actions = _pick_navigation_action(resolved_question.casefold(), session)
        return {
            "reply": rag_answer,
            "answer": rag_answer,
            "actions": [a.model_dump() for a in actions],
            "sources": rag_sources,
            "source": "rag",
            "retrieval": rag_result.get("retrieval", {"top_k": top_k}),
        }

    fallback = built_in_reply(question, ctx, session)
    return {
        "reply": fallback.reply,
        "answer": fallback.reply,
        "actions": [a.model_dump() for a in fallback.actions],
        "sources": [],
        "source": fallback.source,
        "retrieval": {"top_k": top_k},
    }


@router.post("/chat", response_model=None)
def assistant_chat(
    payload: dict = Body(...),
    session: AdminSession = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
):
    # Legacy multi-turn stateless Copilot payload { messages, page } without conversation_id
    if "messages" in payload and "conversation_id" not in payload and not payload.get("persist"):
        try:
            request = ChatRequest.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        if request.messages[-1].role != "user":
            raise HTTPException(422, "The last message must come from the user.")
        ctx = context_for(db, session)
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if api_key:
            try:
                data = ask_gemini(api_key, request, ctx)
                actions = data.get("actions") if isinstance(data.get("actions"), list) else []
                return ChatReply(
                    reply=data["reply"][:2000],
                    actions=valid_actions(actions, session, set(ctx["workstation_ids"].values())),
                    source="gemini",
                )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                pass
        return built_in_reply(request.messages[-1].content, ctx, session)

    # Stateless documentation-only caller { "message": "..." } when persistence/unified flag absent
    if (
        "message" in payload
        and "conversation_id" not in payload
        and not payload.get("persist")
        and not payload.get("unified")
    ):
        message = str(payload.get("message", "")).strip()
        if not message:
            raise HTTPException(status_code=400, detail="A message is required")
        orchestrator = get_rag_orchestrator()
        maintenance_context = MaintenanceService.assistant_context(db, message, session)
        if maintenance_context is not None:
            context, sources = maintenance_context
            if not sources:
                result = {
                    "answer": context,
                    "sources": [],
                    "retrieval": {"top_k": int(orchestrator.config.get("RAG_TOP_K", "5"))},
                }
            else:
                result = orchestrator.answer(message, additional_context=context, additional_sources=sources)
        else:
            result = orchestrator.answer(message)
        return {
            "answer": result["answer"],
            "sources": result["sources"],
            "retrieval": result["retrieval"],
        }

    # Persistent unified Copilot conversation turn
    raw_message = str(payload.get("message", "")).strip()
    if not raw_message:
        raise HTTPException(status_code=400, detail="A message is required")
    if len(raw_message) > 2000:
        raise HTTPException(status_code=422, detail="Message must be 2000 characters or fewer")
    page = str(payload.get("page", "/copilot"))[:100]
    conversation_id = payload.get("conversation_id")

    now = datetime.now(timezone.utc)
    if conversation_id:
        conv = _get_owned_conversation(db, str(conversation_id), session.admin_id)
        existing_msgs = db.scalars(
            select(CopilotMessage)
            .where(CopilotMessage.conversation_id == conv.conversation_id)
            .order_by(CopilotMessage.sequence_index.asc(), CopilotMessage.created_at.asc())
        ).all()
        history = [ChatMessage(role=m.role, content=m.content[:2000]) for m in existing_msgs if m.role in {"user", "assistant"}]
        next_seq = (existing_msgs[-1].sequence_index + 1) if existing_msgs else 0
    else:
        conv = CopilotConversation(
            conversation_id=str(uuid4()),
            admin_id=session.admin_id,
            title=_derive_title(raw_message),
            created_at=now,
            updated_at=now,
        )
        db.add(conv)
        db.flush()
        history = []
        next_seq = 0

    ctx = context_for(db, session)
    result = _run_unified_copilot(
        question=raw_message,
        history=history,
        page=page,
        ctx=ctx,
        session=session,
        db=db,
    )

    if conv.title == "New conversation" or not conv.title.strip():
        conv.title = _derive_title(raw_message)
    conv.updated_at = datetime.now(timezone.utc)

    user_msg = CopilotMessage(
        message_id=str(uuid4()),
        conversation_id=conv.conversation_id,
        sequence_index=next_seq,
        role="user",
        content=raw_message,
        source=None,
        actions_json=[],
        sources_json=[],
        created_at=now,
    )
    assistant_msg = CopilotMessage(
        message_id=str(uuid4()),
        conversation_id=conv.conversation_id,
        sequence_index=next_seq + 1,
        role="assistant",
        content=str(result["reply"]),
        source=str(result["source"]),
        actions_json=list(result["actions"]),
        sources_json=list(result["sources"]),
        created_at=datetime.now(timezone.utc),
    )
    db.add(user_msg)
    db.add(assistant_msg)
    db.commit()
    db.refresh(conv)
    db.refresh(user_msg)
    db.refresh(assistant_msg)

    return {
        "conversation_id": conv.conversation_id,
        "conversation_title": conv.title,
        "user_message": _serialize_message(user_msg),
        "assistant_message": _serialize_message(assistant_msg),
        "reply": result["reply"],
        "answer": result["answer"],
        "actions": result["actions"],
        "sources": result["sources"],
        "source": result["source"],
        "retrieval": result["retrieval"],
    }
