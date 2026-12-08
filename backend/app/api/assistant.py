"""Unified Assistant & Lab Copilot API (/api/v1/assistant/status and /api/v1/assistant/chat)."""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from ..core.database import get_db as _core_get_db
from ..models.models import AdminSession, Device, WorkstationSecurityEvent
from ..services.maintenance import MaintenanceService
from ..services.rag.orchestrator import get_rag_orchestrator
from .admin_overview import overview, require_dashboard_role
from .auth import require_roles
from .intelligence import DEFAULT_MODEL, GEMINI_URL

router = APIRouter(prefix="/api/v1/assistant")


def get_db():
    yield from _core_get_db()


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


PAGES = {
    "/dashboard": "Dashboard: fleet totals, online/offline workstations and recent check-ins",
    "/live-overview": "Live Overview: real-time classroom command stage, telemetry radar and help strip",
    "/intelligence": "Smart Lab Intelligence: Gemini lab health summary and pages open during classes",
    "/lab-view": "Lab View: every lab with its workstations",
    "/labs": "Laboratories: labs and online counts",
    "/computers": "Workstations: search, filter, sort and page through all PCs with live CPU/memory/disk",
    "/activity": "Student Activity: application sessions, browser detections and decisions per PC",
    "/energy-analytics": "Energy Analytics: modeled energy from live CPU load",
    "/alerts": "Alerts: acknowledged and resolved workstation and security alert queue",
    "/security-events": "Security Events: Windows sign-ins, concurrent logins and restricted app or website history",
    "/security-activity": "Security & Activity: practical session activity attribution and restricted app alerts",
    "/lab-assistant": "Lab Assistant: live timetable, workstation inspection, and alert triage",
    "/restricted-applications": "Restricted Applications: blocklist policies for labs",
    "/schedules": "Schedules: practical timetables per lab with subject, batch and teacher context",
    "/subjects-batches": "Subjects & Batches: subject and batch practical schedule assignments",
    "/policies": "Policies: idle shutdown rules, protected work, restricted apps/websites, enforcement",
    "/shutdown": "Shutdown: shutdown history and cancelling a pending shutdown",
    "/overrides": "Overrides: keep a workstation switched on for a time",
    "/reports": "Reports: operational and energy analytics reports with CSV export",
    "/system-health": "System Health: API, database and live connection status",
    "/users": "Users (super admin only): accounts, roles and lab access",
    "/audit-logs": "Audit Logs: authorization history",
    "/settings": "Settings: your session details",
    "/command-center": "Command Center: send a message or lock screens on chosen PCs or a whole lab, and start or end Exam Mode",
    "/help-queue": "Help Queue: students who pressed Raise hand on their PC, oldest first, with acknowledge and resolve",
    "/attendance": "Attendance: present, late and absent students from Windows sign-ins, class lists and CSV export",
    "/vision": "Webcam Vision: privacy-safe seat presence from PC webcams, crowded or empty seats during exams",
    "/enrollment": "Enroll Workstations (lab admins): add PCs with their own credential, rotate or decommission",
}
MANAGE_ROLES = {"SUPER_ADMIN", "LAB_ADMIN"}


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)
    page: str = Field(default="/dashboard", max_length=100)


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
    source: Literal["gemini", "built-in"]


def context_for(db: Session, session: AdminSession) -> dict:
    snapshot = overview(db, session)
    devices = snapshot["devices"]
    lab_ids = [lab["lab_id"] for lab in snapshot["labs"]]
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    security_counts = dict(db.execute(
        select(WorkstationSecurityEvent.kind, func.count())
        .join(Device, Device.device_id == WorkstationSecurityEvent.device_id)
        .where(WorkstationSecurityEvent.recorded_at >= since,
               func.coalesce(Device.lab_id, Device.lab_name).in_(lab_ids) if session.role != "SUPER_ADMIN" else true())
        .group_by(WorkstationSecurityEvent.kind)
    ).all())
    busiest = sorted(
        (d for d in devices if d["online"] and d["latest_telemetry"]),
        key=lambda d: d["latest_telemetry"]["cpu_percent"], reverse=True,
    )[:5]
    return {
        "role": session.role,
        "counts": snapshot["counts"],
        "labs": [lab["name"] for lab in snapshot["labs"]],
        "offline_workstations": [d["pc_number"] for d in devices if not d["online"]][:30],
        "busiest_workstations": [
            {"device_id": d["device_id"], "pc": d["pc_number"], "cpu": d["latest_telemetry"]["cpu_percent"],
             "memory": d["latest_telemetry"]["memory_percent"], "disk": d["latest_telemetry"]["disk_percent"]}
            for d in busiest
        ],
        "workstation_ids": {d["pc_number"]: d["device_id"] for d in devices[:200]},
        "alerts_last_15_min": [{"pc": a["pc_number"], "detail": a["detail"]} for a in snapshot["alerts"][:10]],
        "security_events_last_24h": security_counts,
        "hands_raised": [{"pc": h["pc_number"], "lab": h["lab_name"], "status": h["status"], "message": h["message"]}
                         for h in snapshot.get("help_queue", [])[:10]],
        "labs_in_exam_mode": [lab["name"] for lab in snapshot["labs"] if lab.get("exam_mode")],
    }


def page_allowed(path: str, role: str) -> bool:
    if path not in PAGES:
        return False
    if path == "/users":
        return role == "SUPER_ADMIN"
    if path in {"/enrollment", "/restricted-applications", "/security-events", "/vision"}:
        return role in MANAGE_ROLES
    if role == "LAB_ASSISTANT":
        return path in {"/lab-assistant", "/help-queue", "/security-activity"}
    if role == "SUBJECT_TEACHER":
        return path in {"/security-activity", "/schedules", "/subjects-batches", "/attendance"}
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
            path = (action.path or "").split("?")[0]
            if not page_allowed(path, session.role):
                continue
        elif action.device_id not in device_ids:
            continue
        elif action.type == "create_override":
            if session.role not in {*MANAGE_ROLES, "FACULTY"}:
                continue
            action.minutes = min(max(action.minutes or 60, 15), 1440)
            action.reason = (action.reason or "Requested through Lab Copilot")[:200]
        elif action.type == "cancel_shutdown":
            if session.role not in MANAGE_ROLES:
                continue
            action.reason = (action.reason or "Cancelled through Lab Copilot")[:200]
        accepted.append(action)
    return accepted


def built_in_reply(question: str, ctx: dict, session: AdminSession) -> ChatReply:
    text = question.casefold()
    counts = ctx["counts"]
    keywords = [
        (("hand", "help request", "needs help", "queue", "waiting student"), "/help-queue"),
        (("attendance", "present", "absent", "late", "roster", "class list"), "/attendance"),
        (("exam", "message", "announce", "lock screen", "lock the", "broadcast", "command"), "/command-center"),
        (("camera", "webcam", "vision", "occupied", "seat empty"), "/vision"),
        (("enrol", "enroll", "new pc", "add pc", "credential", "token", "decommission"), "/enrollment"),
        (("offline", "down", "not reporting"), "/computers"),
        (("login", "logon", "sign in", "signed in", "intruder", "restricted", "blocked", "violation"), "/security-events"),
        (("login", "logon", "sign in", "signed in", "intruder", "alert", "security", "restricted", "blocked", "violation"), "/alerts"),
        (("schedule", "timetable", "class"), "/schedules"),
        (("policy", "policies", "rule", "restrict", "block"), "/policies"),
        (("keep on", "override", "render", "stay on"), "/overrides"),
        (("shutdown", "shut down", "power off"), "/shutdown"),
        (("energy", "power", "kwh"), "/energy-analytics"),
        (("report", "export", "csv", "download"), "/reports"),
        (("health", "database", "server", "status"), "/system-health"),
        (("user", "account", "role", "password"), "/users"),
        (("audit", "log"), "/audit-logs"),
        (("activity", "application", "app usage"), "/activity"),
        (("summary", "gemini", "intelligence"), "/intelligence"),
    ]
    actions = []
    for words, path in keywords:
        if any(word in text for word in words) and page_allowed(path, session.role):
            actions.append(Action(type="navigate", path=path, label=f"Open {PAGES[path].split(':')[0]}"))
            break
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
        lines.append("Ask me about raised hands, attendance, exams, messages to students, offline PCs, security alerts, policies or reports, and I'll take you there.")
    return ChatReply(reply=" ".join(lines), actions=actions, source="built-in")


def ask_gemini(api_key: str, request: ChatRequest, ctx: dict) -> dict:
    model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    conversation = "\n".join(f"{m.role.upper()}: {m.content}" for m in request.messages[-10:])
    instructions = (
        "You are Lab Copilot inside SmartLab Guardian, a computer-lab monitoring dashboard. "
        "Answer briefly (max 120 words), plainly, using only the JSON context. Never invent workstations or numbers. "
        "You cannot act directly; you may propose up to 3 actions the user can confirm. "
        "Allowed actions: {type:'navigate', path, label}, {type:'create_override', device_id, minutes, reason, label} "
        "(keeps a PC on), {type:'cancel_shutdown', device_id, reason, label}. Use device_id values from "
        "context.workstation_ids only. Pages: " + json.dumps(PAGES) + ". "
        "Reply with JSON only: {\"reply\": string, \"actions\": [..]}."
    )
    response = httpx.post(
        GEMINI_URL, headers={"x-goog-api-key": api_key}, timeout=25,
        json={
            "model": model, "store": False,
            "input": f"{instructions}\nCURRENT PAGE: {request.page}\nCONTEXT: {json.dumps(ctx)}\n\n{conversation}\nASSISTANT:",
            "generation_config": {"max_output_tokens": 700},
        },
    )
    response.raise_for_status()
    result = response.json()
    text = "\n".join(
        part["text"] for step in result["steps"] if step.get("type") == "model_output"
        for part in step["content"] if part.get("type") == "text"
    ).strip()
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return {"reply": text, "actions": []}
    data = json.loads(match.group(0))
    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        raise ValueError("unexpected assistant output")
    return data


@router.post("/chat")
def assistant_chat(
    payload: dict = Body(...),
    session: AdminSession = Depends(require_dashboard_role),
    db: Session = Depends(get_db),
) -> ChatReply | dict[str, object]:
    if "messages" in payload:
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
                pass  # fall back to built-in guidance below
        return built_in_reply(request.messages[-1].content, ctx, session)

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
