import json
import os
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.models import (
    AdminAccount, AdminLabAssignment, AdminSession, ApplicationUsage, BrowserVisit, Device, Lab,
    LabSchedule, PCTelemetry, WebActivity,
)
from .auth import get_db, require_roles
from .browser_visits import active_schedules

router = APIRouter(prefix="/api/v1/intelligence")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
DEFAULT_MODEL = "gemini-3.1-flash-lite"


class ActivityCount(BaseModel):
    name: str
    workstations: int


class IntelligenceSummary(BaseModel):
    summary: str
    model: str
    sampled_workstations: int
    applications: list[ActivityCount]
    browsers: list[ActivityCount]


class ActiveSession(BaseModel):
    schedule_id: str
    lab: str
    batch: str


class ScheduledPage(ActiveSession):
    url: str
    workstations: int


class ScheduledActivity(BaseModel):
    sessions: list[ActiveSession]
    pages: list[ScheduledPage]


def intelligence_account(
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> AdminSession:
    account = db.get(AdminAccount, session.admin_id)
    if account is None or not account.enabled:
        raise HTTPException(401, "Authentication required")
    return session


def assigned_labs(session: AdminSession):
    return select(AdminLabAssignment.lab_id).where(
        AdminLabAssignment.admin_id == session.admin_id,
        AdminLabAssignment.active.is_(True),
    )


@router.get("/scheduled-activity", response_model=ScheduledActivity)
def scheduled_activity(
    db: Session = Depends(get_db),
    session: AdminSession = Depends(intelligence_account),
) -> ScheduledActivity:
    now = datetime.now(timezone.utc)
    sessions = active_schedules(now).join(Lab, Lab.lab_id == LabSchedule.lab_id).add_columns(Lab.name)
    workstation_count = func.count(func.distinct(BrowserVisit.device_id))
    pages = (
        select(BrowserVisit.schedule_id, Lab.name, BrowserVisit.schedule_name, BrowserVisit.url, workstation_count)
        .join(Lab, Lab.lab_id == BrowserVisit.lab_id)
        .where(BrowserVisit.recorded_at.between(now - timedelta(minutes=5), now))
        .group_by(BrowserVisit.schedule_id, Lab.name, BrowserVisit.schedule_name, BrowserVisit.url)
        .order_by(func.max(BrowserVisit.recorded_at).desc(), BrowserVisit.schedule_id, BrowserVisit.url)
        .limit(30)
    )
    if session.role != "SUPER_ADMIN":
        lab_ids = assigned_labs(session)
        sessions = sessions.where(LabSchedule.lab_id.in_(lab_ids))
        pages = pages.where(BrowserVisit.lab_id.in_(lab_ids))
    return ScheduledActivity(
        sessions=[
            ActiveSession(schedule_id=schedule.schedule_id, lab=lab, batch=schedule.schedule_name)
            for schedule, lab in db.execute(sessions.order_by(Lab.name, LabSchedule.start_time))
        ],
        pages=[
            ScheduledPage(schedule_id=schedule_id, lab=lab, batch=batch, url=url, workstations=count)
            for schedule_id, lab, batch, url, count in db.execute(pages)
        ],
    )


@router.post("/summary", response_model=IntelligenceSummary)
def summarize(
    db: Session = Depends(get_db),
    session: AdminSession = Depends(intelligence_account),
) -> IntelligenceSummary:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(503, "Set GEMINI_API_KEY on the backend to enable summaries.")
    model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL

    devices = select(Device.device_id).where(Device.device_id != "WEB_DASHBOARD")
    if session.role != "SUPER_ADMIN":
        devices = devices.where(func.coalesce(Device.lab_id, Device.lab_name).in_(assigned_labs(session)))

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=5)
    latest = select(
        PCTelemetry.cpu_percent,
        PCTelemetry.memory_percent,
        PCTelemetry.disk_percent,
        func.row_number().over(
            partition_by=PCTelemetry.device_id,
            order_by=(PCTelemetry.collected_at.desc(), PCTelemetry.id.desc()),
        ).label("sample_rank"),
    ).where(PCTelemetry.device_id.in_(devices), PCTelemetry.collected_at.between(cutoff, now)).subquery()
    count, cpu, memory, disk, peak_disk = db.execute(
        select(
            func.count(),
            func.avg(latest.c.cpu_percent),
            func.avg(latest.c.memory_percent),
            func.avg(latest.c.disk_percent),
            func.max(latest.c.disk_percent),
        ).where(latest.c.sample_rank == 1)
    ).one()
    if not count:
        raise HTTPException(404, "No workstation telemetry was received in the last five minutes.")

    application_count = func.count(func.distinct(ApplicationUsage.device_id))
    applications = [
        ActivityCount(name=name, workstations=total)
        for name, total in db.execute(
            select(ApplicationUsage.process_name, application_count)
            .where(ApplicationUsage.device_id.in_(devices), ApplicationUsage.ended_at.between(cutoff, now))
            .group_by(ApplicationUsage.process_name)
            .order_by(application_count.desc(), ApplicationUsage.process_name)
            .limit(10)
        )
    ]
    browser_count = func.count(func.distinct(WebActivity.device_id))
    browsers = [
        ActivityCount(name=name, workstations=total)
        for name, total in db.execute(
            select(WebActivity.browser, browser_count)
            .where(WebActivity.device_id.in_(devices), WebActivity.timestamp.between(cutoff, now))
            .group_by(WebActivity.browser)
            .order_by(browser_count.desc(), WebActivity.browser)
            .limit(10)
        )
    ]

    snapshot = {
        "sampled_workstations": count,
        "average_cpu_percent": round(cpu, 1),
        "average_memory_percent": round(memory, 1),
        "average_disk_used_percent": round(disk, 1),
        "highest_disk_used_percent": round(peak_disk, 1),
    }
    try:
        response = httpx.post(
            GEMINI_URL,
            headers={"x-goog-api-key": api_key},
            json={
                "model": model,
                "store": False,
                "input": (
                    "Write a short plain-text lab health summary for an administrator. "
                    "Use only these aggregate readings from the latest sample per workstation "
                    "in the last five minutes. Mention important resource pressure and one "
                    "manual follow-up if warranted. Do not infer trends, causes, user activity, "
                    "or shutdown eligibility. The readings do not measure electrical energy "
                    "or identify which student batch is present. Use at most three short paragraphs.\n"
                    + json.dumps(snapshot)
                ),
                "generation_config": {"max_output_tokens": 768},
            },
            timeout=25,
        )
        response.raise_for_status()
        result = response.json()
        summary = "\n".join(
            part["text"].strip()
            for step in result["steps"] if step.get("type") == "model_output"
            for part in step["content"] if part.get("type") == "text"
            if part["text"].strip()
        )
    except httpx.TimeoutException:
        raise HTTPException(504, "Gemini took too long to respond. Try again.") from None
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(502, "Gemini could not generate a summary. Check the backend key, model, and quota.") from None
    if result.get("status") != "completed" or not summary:
        raise HTTPException(502, "Gemini returned no complete summary. Try again.")
    return IntelligenceSummary(
        summary=summary, model=model, sampled_workstations=count, applications=applications, browsers=browsers,
    )
