"""Smart Attendance: class rosters matched against real Windows sign-ins on the lab's PCs.

Nobody takes attendance by hand. The agent already reports USER_LOGON / USER_LOGOFF security events, so for a
scheduled class on a given date we rebuild who was signed in, where, and from when:

* present  - signed in on a lab PC at some point during the class, within the grace period
* late     - first seen after start + SMARTLAB_LATE_GRACE_MINUTES
* absent   - on the roster but never signed in during the class
* unexpected - signed in during the class but not on the roster
"""

import csv
import io
import os
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models.models import AdminSession, Device, LabSchedule, LabScheduleContext, RosterEntry, WorkstationSecurityEvent
from .admin_overview import utc
from .auth import get_db, require_lab_access, require_roles

router = APIRouter(prefix="/api/v1")
ATTENDANCE_ROLES = ("SUPER_ADMIN", "LAB_ADMIN", "FACULTY", "SUBJECT_TEACHER")
require_attendance_role = require_roles(*ATTENDANCE_ROLES)
LOOKBACK = timedelta(hours=12)


def grace() -> timedelta:
    try:
        return timedelta(minutes=max(0, int(os.getenv("SMARTLAB_LATE_GRACE_MINUTES", "10"))))
    except ValueError:
        return timedelta(minutes=10)


def account(name: str | None) -> str:
    """DOMAIN\\User, user@domain and User all identify the same student."""
    name = (name or "").strip().rsplit("\\", 1)[-1].split("@", 1)[0]
    return name.casefold()


class RosterItem(BaseModel):
    windows_user: str = Field(min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=255)

    @field_validator("windows_user", mode="after")
    @classmethod
    def normalize(cls, value: str) -> str:
        value = account(value)
        if not value or any(c.isspace() for c in value):
            raise ValueError("Windows user names cannot contain spaces.")
        return value


class RosterUpdate(BaseModel):
    entries: list[RosterItem] = Field(default_factory=list, max_length=1000)


def schedule_for(db: Session, session: AdminSession, schedule_id: str) -> LabSchedule:
    schedule = db.get(LabSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")
    require_lab_access(session, schedule.lab_id, db, "ROSTER", schedule_id)
    if session.role == "SUBJECT_TEACHER":
        context = db.get(LabScheduleContext, schedule_id)
        if context is None or context.teacher_admin_id != session.admin_id:
            raise HTTPException(403, "Schedule access denied")
    return schedule


def roster_rows(db: Session, schedule_id: str) -> list[dict]:
    rows = db.scalars(select(RosterEntry).where(RosterEntry.schedule_id == schedule_id).order_by(RosterEntry.windows_user))
    return [{"windows_user": row.windows_user, "display_name": row.display_name} for row in rows]


@router.get("/schedules/{schedule_id}/roster")
def get_roster(schedule_id: str, db: Session = Depends(get_db), session: AdminSession = Depends(require_attendance_role)) -> list[dict]:
    schedule_for(db, session, schedule_id)
    return roster_rows(db, schedule_id)


@router.put("/schedules/{schedule_id}/roster")
def replace_roster(
    schedule_id: str, payload: RosterUpdate,
    db: Session = Depends(get_db), session: AdminSession = Depends(require_attendance_role),
) -> list[dict]:
    schedule_for(db, session, schedule_id)
    unique: dict[str, RosterItem] = {}
    for item in payload.entries:
        unique.setdefault(item.windows_user, item)
    db.execute(delete(RosterEntry).where(RosterEntry.schedule_id == schedule_id))
    for user, item in unique.items():
        name = (item.display_name or "").strip() or None
        db.add(RosterEntry(schedule_id=schedule_id, windows_user=user, display_name=name))
    db.commit()
    return roster_rows(db, schedule_id)


def class_window(schedule: LabSchedule, day: date) -> tuple[datetime, datetime]:
    if schedule.schedule_date is not None and schedule.schedule_date != day:
        raise HTTPException(409, "This class does not meet on that date.")
    if schedule.schedule_date is None and schedule.weekday is not None and schedule.weekday != day.weekday():
        raise HTTPException(409, "This class does not meet on that weekday.")
    start = datetime.combine(day, schedule.start_time).astimezone().astimezone(timezone.utc)
    end = datetime.combine(day, schedule.end_time).astimezone().astimezone(timezone.utc)
    return start, end


def sign_in_intervals(
    db: Session,
    lab_id: str,
    start: datetime,
    end: datetime,
    workstation_ids: list[str] | None = None,
) -> dict[str, list[tuple]]:
    """Per user: (signed_in_at, signed_out_at or None, device) intervals that overlap the class."""
    filters = [
        Device.lab_id == lab_id,
        WorkstationSecurityEvent.kind.in_(("USER_LOGON", "USER_LOGOFF")),
        WorkstationSecurityEvent.windows_user.is_not(None),
        WorkstationSecurityEvent.recorded_at >= start - LOOKBACK,
        WorkstationSecurityEvent.recorded_at < end,
    ]
    if workstation_ids:
        filters.append(Device.device_id.in_(workstation_ids))
    events = db.execute(
        select(WorkstationSecurityEvent, Device)
        .join(Device, Device.device_id == WorkstationSecurityEvent.device_id)
        .where(*filters)
        .order_by(WorkstationSecurityEvent.recorded_at)
    ).all()
    open_sessions: dict[tuple[str, str], datetime] = {}
    intervals: dict[str, list[tuple]] = {}
    devices: dict[str, Device] = {}
    for event, device in events:
        user = account(event.windows_user)
        if not user:
            continue
        devices[device.device_id] = device
        key = (user, device.device_id)
        at = utc(event.recorded_at)
        if event.kind == "USER_LOGON":
            open_sessions.setdefault(key, at)
        elif key in open_sessions:
            began = open_sessions.pop(key)
            if at > start:
                intervals.setdefault(user, []).append((began, at, device))
    for (user, device_id), began in open_sessions.items():
        intervals.setdefault(user, []).append((began, None, devices[device_id]))
    return intervals


def attendance_report(db: Session, schedule: LabSchedule, day: date) -> dict:
    start, end = class_window(schedule, day)
    now = datetime.now(timezone.utc)
    roster = {row["windows_user"]: row["display_name"] for row in roster_rows(db, schedule.schedule_id)}
    context = db.get(LabScheduleContext, schedule.schedule_id)
    workstation_ids = context.workstation_ids if context and context.workstation_ids else None
    seen = {}
    for user, spans in sign_in_intervals(db, schedule.lab_id, start, end, workstation_ids).items():
        first = min(spans, key=lambda span: span[0])
        seats = sorted({span[2].pc_number for span in spans})
        seen[user] = {
            "first_seen": max(first[0], start), "signed_in_at": first[0],
            "last_seen": max((span[1] or min(now, end)) for span in spans),
            "seat": first[2].pc_number, "device_id": first[2].device_id, "seats": seats,
        }
    late_after = start + grace()
    students = []
    for user in sorted(set(roster) | set(seen)):
        record = seen.get(user)
        if record is None:
            status = "ABSENT" if now >= start else "NOT_STARTED"
        elif user not in roster and roster:
            status = "UNEXPECTED"
        else:
            status = "LATE" if record["first_seen"] > late_after else "PRESENT"
        students.append({
            "windows_user": user, "display_name": roster.get(user), "status": status,
            "on_roster": user in roster, **(record or {"first_seen": None, "last_seen": None, "signed_in_at": None, "seat": None, "device_id": None, "seats": []}),
        })
    counts = {key: sum(1 for s in students if s["status"] == key) for key in ("PRESENT", "LATE", "ABSENT", "UNEXPECTED")}
    not_started_count = sum(1 for s in students if s["status"] == "NOT_STARTED")
    if not_started_count > 0 or now < start:
        counts["NOT_STARTED"] = not_started_count
    return {
        "schedule_id": schedule.schedule_id, "schedule_name": schedule.schedule_name, "lab_id": schedule.lab_id,
        "date": day.isoformat(), "starts_at": start, "ends_at": end, "in_progress": start <= now < end,
        "grace_minutes": int(grace().total_seconds() // 60), "roster_size": len(roster), "counts": counts,
        "students": students,
    }


@router.get("/attendance")
def attendance(
    schedule_id: str, day: date | None = Query(default=None, alias="date"),
    db: Session = Depends(get_db), session: AdminSession = Depends(require_attendance_role),
) -> dict:
    schedule = schedule_for(db, session, schedule_id)
    return attendance_report(db, schedule, day or datetime.now().astimezone().date())


def safe_cell(value) -> str:
    text = "" if value is None else str(value)
    # Keep spreadsheet programs from evaluating names such as "=cmd|..." as formulas.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/attendance.csv")
def attendance_csv(
    schedule_id: str, day: date | None = Query(default=None, alias="date"),
    db: Session = Depends(get_db), session: AdminSession = Depends(require_attendance_role),
) -> Response:
    schedule = schedule_for(db, session, schedule_id)
    report = attendance_report(db, schedule, day or datetime.now().astimezone().date())
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Class", "Date", "Windows user", "Name", "Status", "First seen", "Seat"])
    for student in report["students"]:
        first = student["first_seen"].astimezone().strftime("%H:%M") if student["first_seen"] else ""
        writer.writerow([safe_cell(v) for v in (
            report["schedule_name"], report["date"], student["windows_user"], student["display_name"],
            student["status"], first, student["seat"],
        )])
    filename = f"attendance-{report['date']}.csv"
    return Response(buffer.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
