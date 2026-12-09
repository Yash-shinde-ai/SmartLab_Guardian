from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
import re
import textwrap
from typing import Iterable

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..api.auth import require_lab_access
from ..core.freshness import FUTURE_CLOCK_SKEW_SECONDS, TELEMETRY_FRESH_SECONDS
from ..models.models import (
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    Alert,
    ApplicationUsage,
    AuthorizationAuditEvent,
    Device,
    DeviceSession,
    Lab,
    LabSchedule,
    MonitoringPolicy,
    PCTelemetry,
    ShutdownEvent,
    WorkstationHourlyUsage,
    WorkstationOverride,
    WorkstationStateHistory,
)
from ..schemas.reporting import (
    ReportAlertRow,
    ReportAppliedFilters,
    ReportAuditAccess,
    ReportAuditRow,
    ReportBreakdownPoint,
    ReportDataCoverage,
    ReportEnergyRow,
    ReportOverviewSummary,
    ReportResponse,
    ReportTrendPoint,
    ReportWorkstationRow,
)
from .alert_service import AlertService
from .energy_analytics import EnergyAnalyticsService, _bucket_boundaries, _is_simulated_event
from .intelligence import (
    WorkstationIntelligenceEngine,
    get_latest_activity,
    select_active_monitoring_policy,
    select_latest_fresh_activity,
)

VALID_REPORT_CATEGORIES = {
    "OVERVIEW",
    "WORKSTATION_ACTIVITY",
    "ENERGY_USAGE",
    "IDLE_UTILIZATION",
    "ALERTS_INCIDENTS",
    "ADMINISTRATIVE_AUDIT",
}

VALID_TIME_RANGES = {"today", "week", "month", "all", "custom"}
VALID_GRANULARITIES = {"daily", "weekly", "monthly"}
WORKSTATION_STATES_FILTER = {"ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED", "UNKNOWN", "OFFLINE"}
ALERT_STATUS_FILTER = {"OPEN", "ACKNOWLEDGED", "RESOLVED", "INVESTIGATING", "DISMISSED"}
ALERT_SEVERITY_FILTER = {"CRITICAL", "HIGH", "WARNING", "MEDIUM", "INFO", "LOW"}
AUDIT_RESULT_FILTER = {"ALLOWED", "DENIED"}


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _csv_escape(value: object) -> str:
    text = "" if value is None else str(value)
    if re.match(r"^[\t\r ]*[=+\-@]", text):
        text = f"'{text}"
    return f'"{text.replace(chr(34), chr(34) * 2)}"'


def _pdf_ascii(text: object) -> str:
    raw = "" if text is None else str(text)
    normalized = (
        raw.replace("\u20b9", "INR ")
        .replace("\u2082", "2")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2022", "*")
        .replace("\u00b7", "|")
    )
    return "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in normalized)


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf_document(lines: list[tuple[str, bool]]) -> bytes:
    """Builds a minimal valid multi-page PDF 1.4 document with Helvetica fonts."""
    page_width = 595
    page_height = 842
    margin_left = 40
    top_y = 800
    line_step = 13
    max_lines_per_page = 56

    wrapped_lines: list[tuple[str, bool]] = []
    for raw_text, is_bold in lines:
        clean_line = _pdf_ascii(raw_text)
        limit = 90 if is_bold else 102
        if not clean_line:
            wrapped_lines.append(("", is_bold))
        elif len(clean_line) <= limit:
            wrapped_lines.append((clean_line, is_bold))
        else:
            for chunk in textwrap.wrap(
                clean_line,
                width=limit,
                break_long_words=True,
                break_on_hyphens=False,
            ):
                wrapped_lines.append((chunk, is_bold))

    pages_lines: list[list[tuple[str, bool]]] = [
        wrapped_lines[idx : idx + max_lines_per_page]
        for idx in range(0, max(1, len(wrapped_lines)), max_lines_per_page)
    ]

    objects: list[str] = []
    # Object 1: Catalog, Object 2: Pages, Object 3: Helvetica, Object 4: Helvetica-Bold
    num_pages = len(pages_lines)
    page_obj_ids = [5 + i * 2 for i in range(num_pages)]
    kids_ref = " ".join(f"{pid} 0 R" for pid in page_obj_ids)

    objects.append("<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids_ref}] /Count {num_pages} >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    for idx, page_rows in enumerate(pages_lines):
        page_id = 5 + idx * 2
        content_id = page_id + 1
        stream_cmds = ["BT"]
        y = top_y
        for raw_text, is_bold in page_rows:
            font = "/F2" if is_bold else "/F1"
            size = 11 if is_bold else 9
            escaped = _pdf_escape(_pdf_ascii(raw_text)[:106])
            stream_cmds.append(f"{font} {size} Tf")
            stream_cmds.append(f"1 0 0 1 {margin_left} {y} Tm")
            stream_cmds.append(f"({escaped}) Tj")
            y -= line_step
        footer = f"Page {idx + 1} of {num_pages} | SmartLab Guardian Report"
        stream_cmds.append("/F1 8 Tf")
        stream_cmds.append(f"1 0 0 1 {margin_left} 24 Tm")
        stream_cmds.append(f"({_pdf_escape(footer)}) Tj")
        stream_cmds.append("ET")
        stream_body = "\n".join(stream_cmds)
        stream_bytes = stream_body.encode("ascii")

        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_width} {page_height}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>"
        )
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n{stream_body}\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n{body}\nendobj\n".encode("ascii"))

    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


class ReportingService:
    """Generates privacy-safe, lab-scoped operational reports from live SmartLab data."""

    @staticmethod
    def build_report(
        db: Session,
        session: AdminSession,
        category: str = "WORKSTATION_ACTIVITY",
        time_range: str = "today",
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        lab_id: str | None = None,
        device_id: str | None = None,
        granularity: str = "daily",
        status_filter: str | None = None,
        severity_filter: str | None = None,
        search: str | None = None,
    ) -> ReportResponse:
        normalized_category = (category or "WORKSTATION_ACTIVITY").strip().upper()
        if normalized_category not in VALID_REPORT_CATEGORIES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid report category '{category}'",
            )

        normalized_range = (time_range or "today").strip().lower()
        if normalized_range not in VALID_TIME_RANGES:
            raise HTTPException(
                status_code=400,
                detail="time_range must be today, week, month, all, or custom",
            )

        normalized_granularity = (granularity or "daily").strip().lower()
        if normalized_granularity not in VALID_GRANULARITIES:
            raise HTTPException(
                status_code=400,
                detail="granularity must be daily, weekly, or monthly",
            )

        if normalized_category == "ADMINISTRATIVE_AUDIT" and session.role not in {"SUPER_ADMIN", "LAB_ADMIN"}:
            raise HTTPException(
                status_code=403,
                detail="Administrative role required to access administrative audit reports",
            )

        now_utc = datetime.now(timezone.utc)
        resolved_start = _as_utc(start_time)
        resolved_end = _as_utc(end_time) or now_utc

        if normalized_range == "custom":
            if resolved_start is None:
                raise HTTPException(status_code=400, detail="start_time is required for custom time_range")
            reporting_period = "custom"
        elif resolved_start is not None:
            reporting_period = "custom"
        elif normalized_range == "today":
            resolved_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            reporting_period = "today"
        elif normalized_range == "week":
            resolved_start = now_utc - timedelta(days=7)
            reporting_period = "this_week"
        elif normalized_range == "month":
            resolved_start = now_utc - timedelta(days=30)
            reporting_period = "this_month"
        else:
            resolved_start = None
            reporting_period = "all_time"

        if resolved_end > now_utc + timedelta(seconds=5):
            raise HTTPException(status_code=400, detail="end_time cannot be in the future")
        if resolved_start is not None and resolved_start > resolved_end:
            raise HTTPException(status_code=400, detail="start_time must be before end_time")

        clean_lab_id = lab_id.strip() if isinstance(lab_id, str) and lab_id.strip() else None
        clean_device_id = device_id.strip() if isinstance(device_id, str) and device_id.strip() else None
        clean_status = status_filter.strip().upper() if isinstance(status_filter, str) and status_filter.strip() else None
        clean_severity = severity_filter.strip().upper() if isinstance(severity_filter, str) and severity_filter.strip() else None
        clean_search = search.strip() if isinstance(search, str) and search.strip() else None

        if clean_status == "ALL":
            clean_status = None
        if clean_severity == "ALL":
            clean_severity = None

        # Role-based lab scope
        if session.role == "SUPER_ADMIN":
            accessible_labs = db.query(Lab).filter(Lab.active.is_(True)).order_by(Lab.name).all()
            if clean_lab_id:
                target_lab = db.get(Lab, clean_lab_id)
                if target_lab is None:
                    raise HTTPException(status_code=404, detail="Laboratory not found")
                accessible_labs = [target_lab]
        elif session.role in {"LAB_ADMIN", "FACULTY"}:
            if clean_lab_id:
                target_lab = db.get(Lab, clean_lab_id)
                if target_lab is None:
                    raise HTTPException(status_code=404, detail="Laboratory not found")
                require_lab_access(session, clean_lab_id, db, resource_type="REPORT", resource_id=clean_lab_id)
                accessible_labs = [target_lab]
            else:
                assigned_ids = [
                    row[0]
                    for row in db.query(AdminLabAssignment.lab_id)
                    .filter_by(admin_id=session.admin_id, active=True)
                    .all()
                ]
                accessible_labs = (
                    db.query(Lab).filter(Lab.lab_id.in_(assigned_ids), Lab.active.is_(True)).order_by(Lab.name).all()
                    if assigned_ids
                    else []
                )
        else:
            raise HTTPException(status_code=403, detail="Insufficient role")

        accessible_lab_ids = [lab.lab_id for lab in accessible_labs]
        accessible_lab_names = [lab.name for lab in accessible_labs]
        labs_by_id = {lab.lab_id: lab for lab in db.query(Lab).all()}
        labs_by_name = {lab.name: lab for lab in labs_by_id.values()}

        # Fetch operational devices in scope
        device_query = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
        )
        if accessible_lab_ids:
            device_query = device_query.filter(
                (Device.lab_id.in_(accessible_lab_ids))
                | (Device.lab_name.in_(accessible_lab_ids))
                | (Device.lab_name.in_(accessible_lab_names))
            )
        else:
            device_query = device_query.filter(False)

        all_devices = device_query.order_by(Device.lab_id, Device.pc_number).all()

        selected_device_label: str | None = None
        if clean_device_id:
            target_device = db.get(Device, clean_device_id)
            if (
                target_device is None
                or target_device.device_id == "WEB_DASHBOARD"
                or target_device.decommissioned_at is not None
            ):
                if session.role == "SUPER_ADMIN":
                    raise HTTPException(status_code=404, detail="Device not found")
                raise HTTPException(status_code=403, detail="Laboratory access denied")

            dev_lab_obj = None
            if target_device.lab_id and target_device.lab_id in labs_by_id:
                dev_lab_obj = labs_by_id[target_device.lab_id]
            elif target_device.lab_name:
                dev_lab_obj = labs_by_id.get(target_device.lab_name) or labs_by_name.get(target_device.lab_name)

            dev_lab_ref = dev_lab_obj.lab_id if dev_lab_obj is not None else (target_device.lab_id or target_device.lab_name)
            if session.role != "SUPER_ADMIN":
                require_lab_access(session, dev_lab_ref, db, resource_type="REPORT", resource_id=target_device.device_id)
            if clean_lab_id is not None and dev_lab_ref != clean_lab_id:
                raise HTTPException(status_code=400, detail="device_id does not belong to the selected lab")
            all_devices = [target_device]
            selected_device_label = f"{target_device.pc_number} ({target_device.device_name})"

        all_device_ids = [d.device_id for d in all_devices]

        # Delegate energy & duration calculations to EnergyAnalyticsService
        energy_analytics = EnergyAnalyticsService.calculate_energy_savings(
            db=db,
            session=session,
            time_range="all" if (resolved_start is not None or normalized_range == "custom") else normalized_range,
            start_time=resolved_start,
            end_time=min(resolved_end, now_utc),
            lab_id=clean_lab_id,
            device_id=clean_device_id,
            granularity=normalized_granularity,
        )

        energy_savings_by_dev = {
            dev.device_id: dev
            for lab_item in energy_analytics.labs
            for dev in lab_item.workstations
        }
        energy_duration_by_dev = {dev.device_id: dev for dev in energy_analytics.devices}

        heartbeat_timeout = float(os.getenv("SMARTLAB_HEARTBEAT_TIMEOUT", "30.0"))
        engine = WorkstationIntelligenceEngine(offline_threshold_seconds=heartbeat_timeout)

        # Evaluate current workstation state & freshness safely (strictly read-only)
        fresh_telemetry_count = 0
        fresh_activity_count = 0
        online_count = 0
        latest_telemetry_at: datetime | None = None
        latest_activity_at: datetime | None = None
        state_counts: dict[str, int] = {
            "ACTIVE": 0,
            "IDLE": 0,
            "BACKGROUND_WORK": 0,
            "LIKELY_UNUSED": 0,
            "UNKNOWN": 0,
            "OFFLINE": 0,
        }

        # Active overrides count
        active_overrides_by_dev: dict[str, int] = {}
        if all_device_ids:
            active_override_rows = (
                db.query(WorkstationOverride)
                .filter(
                    WorkstationOverride.device_id.in_(all_device_ids),
                    WorkstationOverride.status == "ACTIVE",
                )
                .all()
            )
            for ov in active_override_rows:
                exp = _as_utc(ov.expires_at)
                if exp is not None and exp > now_utc:
                    active_overrides_by_dev[ov.device_id] = active_overrides_by_dev.get(ov.device_id, 0) + 1

        # Enabled schedules & active policies count in scope
        enabled_schedules_count = (
            db.query(LabSchedule)
            .filter(LabSchedule.lab_id.in_(accessible_lab_ids), LabSchedule.enabled.is_(True))
            .count()
            if accessible_lab_ids
            else 0
        )
        policy_query = db.query(MonitoringPolicy).filter(MonitoringPolicy.enabled.is_(True))
        if accessible_lab_ids:
            if session.role == "SUPER_ADMIN" and clean_lab_id is None:
                policy_query = policy_query.filter(
                    or_(MonitoringPolicy.lab_id.in_(accessible_lab_ids), MonitoringPolicy.lab_id.is_(None))
                )
            else:
                policy_query = policy_query.filter(MonitoringPolicy.lab_id.in_(accessible_lab_ids))
        else:
            policy_query = policy_query.filter(False)
        active_policies_count = 0
        for pol in policy_query.all():
            eff_from = _as_utc(pol.effective_from)
            eff_until = _as_utc(pol.effective_until)
            if eff_from and eff_from <= now_utc and (eff_until is None or eff_until > now_utc):
                active_policies_count += 1

        # Evidence in reporting window per device (including rolled-up hourly buckets)
        devices_with_evidence: set[str] = set()
        rolled_up_evidence_devices: set[str] = set()
        if all_device_ids:
            telem_ev_q = db.query(PCTelemetry.device_id).filter(
                PCTelemetry.device_id.in_(all_device_ids),
                PCTelemetry.collected_at <= resolved_end,
            )
            act_ev_q = db.query(WorkstationStateHistory.device_id).filter(
                WorkstationStateHistory.device_id.in_(all_device_ids),
                WorkstationStateHistory.recorded_at <= resolved_end,
            )
            sess_ev_q = db.query(DeviceSession.device_id).filter(
                DeviceSession.device_id.in_(all_device_ids),
                DeviceSession.started_at <= resolved_end,
            )
            hourly_ev_q = db.query(WorkstationHourlyUsage.device_id).filter(
                WorkstationHourlyUsage.device_id.in_(all_device_ids),
                WorkstationHourlyUsage.hour_start <= resolved_end,
                or_(
                    WorkstationHourlyUsage.telemetry_samples > 0,
                    WorkstationHourlyUsage.activity_samples > 0,
                ),
            )
            if resolved_start is not None:
                telem_ev_q = telem_ev_q.filter(PCTelemetry.collected_at >= resolved_start)
                act_ev_q = act_ev_q.filter(WorkstationStateHistory.recorded_at >= resolved_start)
                sess_ev_q = sess_ev_q.filter(
                    or_(DeviceSession.ended_at.is_(None), DeviceSession.ended_at >= resolved_start)
                )
                hourly_ev_q = hourly_ev_q.filter(
                    WorkstationHourlyUsage.hour_start >= resolved_start.replace(minute=0, second=0, microsecond=0)
                )
            for row in telem_ev_q.distinct().all():
                devices_with_evidence.add(row[0])
            for row in act_ev_q.distinct().all():
                devices_with_evidence.add(row[0])
            for row in sess_ev_q.distinct().all():
                devices_with_evidence.add(row[0])
            for row in hourly_ev_q.distinct().all():
                rolled_up_evidence_devices.add(row[0])
                devices_with_evidence.add(row[0])

        # Shutdown event breakdown in reporting period
        shutdown_counts = {
            "total": 0,
            "completed": 0,
            "cancelled": 0,
            "failed": 0,
            "simulated": 0,
        }
        if all_device_ids:
            shut_q = db.query(ShutdownEvent).filter(
                ShutdownEvent.device_id.in_(all_device_ids),
                ShutdownEvent.created_at <= resolved_end,
            )
            if resolved_start is not None:
                shut_q = shut_q.filter(ShutdownEvent.created_at >= resolved_start)
            for sev in shut_q.all():
                shutdown_counts["total"] += 1
                st = (sev.status or "").upper()
                if _is_simulated_event(sev):
                    shutdown_counts["simulated"] += 1
                elif st in {"COMPLETED", "EXECUTED"}:
                    shutdown_counts["completed"] += 1
                elif st == "CANCELLED":
                    shutdown_counts["cancelled"] += 1
                elif st == "FAILED":
                    shutdown_counts["failed"] += 1

        workstation_rows_all: list[ReportWorkstationRow] = []
        for device in all_devices:
            last_seen = _as_utc(device.last_seen_at)
            is_online = last_seen is not None and (now_utc - last_seen).total_seconds() <= heartbeat_timeout
            if is_online:
                online_count += 1

            telemetry = (
                db.query(PCTelemetry)
                .filter_by(device_id=device.device_id)
                .order_by(PCTelemetry.collected_at.desc())
                .first()
            )
            telem_ts = _as_utc(telemetry.collected_at) if telemetry is not None else None
            if telem_ts is not None and (latest_telemetry_at is None or telem_ts > latest_telemetry_at):
                latest_telemetry_at = telem_ts
            telem_age = (now_utc - telem_ts).total_seconds() if telem_ts is not None else None
            telem_fresh = (
                telemetry is not None
                and telem_age is not None
                and -FUTURE_CLOCK_SKEW_SECONDS <= telem_age <= TELEMETRY_FRESH_SECONDS
            )
            if telem_fresh:
                fresh_telemetry_count += 1

            fresh_act = select_latest_fresh_activity(db, device.device_id, now_utc)
            any_act = fresh_act or get_latest_activity(db, device.device_id)
            act_ts = _as_utc(any_act.recorded_at) if any_act is not None else None
            if act_ts is not None and (latest_activity_at is None or act_ts > latest_activity_at):
                latest_activity_at = act_ts
            act_fresh = fresh_act is not None
            if act_fresh:
                fresh_activity_count += 1

            app = (
                db.query(ApplicationUsage)
                .filter_by(device_id=device.device_id)
                .order_by(ApplicationUsage.started_at.desc())
                .first()
            )
            ov_candidates = (
                db.query(WorkstationOverride)
                .filter_by(device_id=device.device_id, status="ACTIVE")
                .order_by(WorkstationOverride.expires_at.desc())
                .all()
            )
            ov = next(
                (item for item in ov_candidates if (_as_utc(item.expires_at) or now_utc) > now_utc),
                None,
            )
            policy = select_active_monitoring_policy(db, device, now_utc)
            schedule = (
                db.query(LabSchedule).filter_by(lab_id=device.lab_id, enabled=True).first()
                if device.lab_id
                else None
            )
            intel = engine.evaluate(
                device=device,
                telemetry=telemetry,
                activity=any_act,
                application=app,
                override=ov,
                policy=policy,
                schedule=schedule,
                now=now_utc,
            )
            st_key = intel.state if intel.state in state_counts else "UNKNOWN"
            state_counts[st_key] += 1

            e_sav = energy_savings_by_dev.get(device.device_id)
            e_dur = energy_duration_by_dev.get(device.device_id)
            active_sec = round(e_dur.active_duration_seconds, 2) if e_dur else 0.0
            idle_sec = round(e_dur.idle_duration_seconds, 2) if e_dur else 0.0
            bg_sec = round(e_dur.background_work_duration_seconds, 2) if e_dur else 0.0
            total_sec = active_sec + idle_sec + bg_sec
            util_pct = round(((active_sec + bg_sec) / total_sec) * 100.0, 1) if total_sec > 0.0 else None

            if not is_online:
                data_status = "OFFLINE"
            elif telem_fresh and act_fresh:
                data_status = "MEASURED_TELEMETRY"
            elif telemetry is None and any_act is None:
                data_status = "NO_DATA"
            else:
                data_status = "STALE"

            workstation_rows_all.append(
                ReportWorkstationRow(
                    device_id=device.device_id,
                    pc_number=device.pc_number,
                    device_name=device.device_name,
                    lab_id=device.lab_id,
                    lab_name=device.lab_name,
                    current_state=intel.state,
                    decision=intel.decision,
                    reason=intel.reason,
                    telemetry_fresh=telem_fresh,
                    activity_fresh=act_fresh,
                    cpu_percent=round(telemetry.cpu_percent, 1) if telem_fresh and telemetry is not None else None,
                    memory_percent=round(telemetry.memory_percent, 1) if telem_fresh and telemetry is not None else None,
                    disk_percent=round(telemetry.disk_percent, 1) if telem_fresh and telemetry is not None else None,
                    idle_seconds=round(fresh_act.idle_seconds, 1) if act_fresh and fresh_act and fresh_act.idle_seconds is not None else None,
                    active_duration_seconds=active_sec,
                    idle_duration_seconds=idle_sec,
                    background_work_duration_seconds=bg_sec,
                    utilization_percent=util_pct,
                    energy_consumed_kwh=e_dur.energy_consumed_kwh if e_dur else 0.0,
                    potential_energy_avoided_kwh=e_sav.potential_energy_avoided_kwh if e_sav else 0.0,
                    estimated_cost=e_dur.estimated_cost if e_dur else None,
                    shutdown_events_count=e_sav.shutdown_commands_dispatched_count if e_sav else 0,
                    simulated_events_count=e_sav.simulated_events_count if e_sav else 0,
                    active_override_count=active_overrides_by_dev.get(device.device_id, 0),
                    last_seen_at=last_seen,
                    data_status=data_status,
                )
            )

        # Energy rows from EnergyAnalyticsService
        energy_rows_all: list[ReportEnergyRow] = []
        for d_dur in energy_analytics.devices:
            if clean_device_id and d_dur.device_id != clean_device_id:
                continue
            d_sav = energy_savings_by_dev.get(d_dur.device_id)
            energy_rows_all.append(
                ReportEnergyRow(
                    device_id=d_dur.device_id,
                    pc_number=d_dur.pc_number,
                    device_name=d_dur.device_name,
                    lab_id=d_dur.lab_id,
                    lab_name=d_dur.lab_name,
                    energy_consumed_kwh=d_dur.energy_consumed_kwh,
                    estimated_cost=d_dur.estimated_cost,
                    saved_hours=d_sav.saved_hours if d_sav else 0.0,
                    potential_energy_avoided_kwh=d_sav.potential_energy_avoided_kwh if d_sav else 0.0,
                    potential_cost_avoided=d_sav.potential_cost_avoided if d_sav else None,
                    co2_avoided_kg=d_sav.co2_avoided_kg if d_sav else None,
                    shutdown_commands_dispatched_count=d_sav.shutdown_commands_dispatched_count if d_sav else 0,
                    simulated_events_count=d_sav.simulated_events_count if d_sav else 0,
                    incomplete_or_failed_events_count=d_sav.incomplete_or_failed_events_count if d_sav else 0,
                    active_duration_seconds=d_dur.active_duration_seconds,
                    idle_duration_seconds=d_dur.idle_duration_seconds,
                    background_work_duration_seconds=d_dur.background_work_duration_seconds,
                    measurement_type=d_dur.measurement_type,
                )
            )

        # Alerts query respecting legacy lab resolution and date range
        alerts_all_raw = db.query(Alert).filter(Alert.created_at <= resolved_end)
        if resolved_start is not None:
            alerts_all_raw = alerts_all_raw.filter(Alert.created_at >= resolved_start)
        if clean_device_id is not None:
            alerts_all_raw = alerts_all_raw.filter(Alert.device_id == clean_device_id)

        all_known_devices_map = {d.device_id: d for d in db.query(Device).all()}
        accessible_lab_id_set = set(accessible_lab_ids)
        scoped_alerts: list[ReportAlertRow] = []
        resolution_durations_min: list[float] = []

        for alt in alerts_all_raw.order_by(Alert.created_at.desc(), Alert.alert_id.desc()).all():
            alt_dev = all_known_devices_map.get(alt.device_id) if alt.device_id else None
            eff_lab, eff_lab_id = AlertService._resolve_effective_alert_context(
                alt, alt_dev, labs_by_id, labs_by_name
            )
            if session.role != "SUPER_ADMIN":
                if eff_lab_id is None or eff_lab_id not in accessible_lab_id_set:
                    continue
            elif clean_lab_id is not None and eff_lab_id != clean_lab_id:
                continue

            if clean_status and clean_status in ALERT_STATUS_FILTER and (alt.status or "").upper() != clean_status:
                continue
            if clean_severity and clean_severity in ALERT_SEVERITY_FILTER and (alt.severity or "").upper() != clean_severity:
                continue
            if clean_search and normalized_category == "ALERTS_INCIDENTS":
                hay = f"{alt.title} {alt.description} {alt.category} {alt.source} {alt_dev.pc_number if alt_dev else ''}".lower()
                if clean_search.lower() not in hay:
                    continue

            created_utc = _as_utc(alt.created_at) or now_utc
            ack_utc = _as_utc(alt.acknowledged_at)
            res_utc = _as_utc(alt.resolved_at)
            if res_utc is not None and res_utc >= created_utc:
                resolution_durations_min.append((res_utc - created_utc).total_seconds() / 60.0)

            scoped_alerts.append(
                ReportAlertRow(
                    alert_id=alt.alert_id,
                    title=alt.title,
                    severity=(alt.severity or "INFO").upper(),
                    category=alt.category or "System",
                    status=(alt.status or "OPEN").upper(),
                    lab_id=eff_lab_id,
                    lab_name=eff_lab.name if eff_lab else (alt_dev.lab_name if alt_dev else None),
                    device_id=alt.device_id,
                    pc_number=alt_dev.pc_number if alt_dev else None,
                    source=alt.source or "System Monitor",
                    system_decision=alt.system_decision,
                    created_at=created_utc,
                    acknowledged_at=ack_utc,
                    resolved_at=res_utc,
                )
            )

        # Authorization audit logs (strictly SUPER_ADMIN and LAB_ADMIN only)
        audit_authorized = session.role in {"SUPER_ADMIN", "LAB_ADMIN"}
        audit_access = ReportAuditAccess(
            authorized=audit_authorized,
            reason=None if audit_authorized else "Administrative audit logs are restricted to SUPER_ADMIN and LAB_ADMIN roles.",
        )
        scoped_audits: list[ReportAuditRow] = []
        audit_allowed_count = 0
        audit_denied_count = 0

        if audit_authorized:
            audit_q = db.query(AuthorizationAuditEvent).filter(AuthorizationAuditEvent.recorded_at <= resolved_end)
            if resolved_start is not None:
                audit_q = audit_q.filter(AuthorizationAuditEvent.recorded_at >= resolved_start)
            if clean_lab_id is not None:
                audit_q = audit_q.filter(AuthorizationAuditEvent.resource_lab_id == clean_lab_id)
            elif session.role != "SUPER_ADMIN":
                if accessible_lab_ids:
                    audit_q = audit_q.filter(AuthorizationAuditEvent.resource_lab_id.in_(accessible_lab_ids))
                else:
                    audit_q = audit_q.filter(False)
            if clean_device_id is not None:
                audit_q = audit_q.filter(
                    or_(
                        AuthorizationAuditEvent.resource_id == clean_device_id,
                        AuthorizationAuditEvent.resource_id.like(f"{clean_device_id}:%"),
                    )
                )
            if clean_status and clean_status in AUDIT_RESULT_FILTER:
                audit_q = audit_q.filter(AuthorizationAuditEvent.result == clean_status)

            raw_audits = (
                audit_q.order_by(
                    AuthorizationAuditEvent.recorded_at.desc(),
                    AuthorizationAuditEvent.event_id.desc(),
                )
                .limit(500)
                .all()
            )
            admin_ids = {r.admin_id for r in raw_audits if r.admin_id}
            admin_map = (
                {a.admin_id: a for a in db.query(AdminAccount).filter(AdminAccount.admin_id.in_(admin_ids)).all()}
                if admin_ids
                else {}
            )
            for r in raw_audits:
                adm = admin_map.get(r.admin_id)
                lab_obj = labs_by_id.get(r.resource_lab_id)
                row_obj = ReportAuditRow(
                    event_id=r.event_id,
                    recorded_at=_as_utc(r.recorded_at) or now_utc,
                    admin_id=r.admin_id,
                    admin_username=adm.username if adm else None,
                    admin_role=adm.role if adm else None,
                    resource_type=r.resource_type,
                    resource_id=r.resource_id,
                    resource_lab_id=r.resource_lab_id,
                    lab_name=lab_obj.name if lab_obj else None,
                    result=r.result,
                )
                if clean_search and normalized_category == "ADMINISTRATIVE_AUDIT":
                    hay = f"{row_obj.admin_username or ''} {row_obj.resource_type} {row_obj.resource_id} {row_obj.lab_name or ''} {row_obj.result}".lower()
                    if clean_search.lower() not in hay:
                        continue
                scoped_audits.append(row_obj)
                if (row_obj.result or "").upper() == "DENIED":
                    audit_denied_count += 1
                else:
                    audit_allowed_count += 1

        # Apply search & status filters cleanly to workstation and energy tables
        filtered_workstation_rows = workstation_rows_all
        if clean_status and clean_status in WORKSTATION_STATES_FILTER and normalized_category in {"WORKSTATION_ACTIVITY", "IDLE_UTILIZATION", "OVERVIEW"}:
            filtered_workstation_rows = [r for r in filtered_workstation_rows if r.current_state == clean_status]
        if clean_search and normalized_category in {"WORKSTATION_ACTIVITY", "IDLE_UTILIZATION", "OVERVIEW"}:
            needle = clean_search.lower()
            filtered_workstation_rows = [
                r for r in filtered_workstation_rows
                if needle in f"{r.device_id} {r.pc_number} {r.device_name} {r.lab_name} {r.current_state} {r.reason}".lower()
            ]

        filtered_energy_rows = energy_rows_all
        if normalized_category == "ENERGY_USAGE":
            if clean_status == "WITH_SHUTDOWNS":
                filtered_energy_rows = [r for r in filtered_energy_rows if r.shutdown_commands_dispatched_count > 0]
            elif clean_status == "WITH_SIMULATED":
                filtered_energy_rows = [r for r in filtered_energy_rows if r.simulated_events_count > 0]
            elif clean_status == "NO_SHUTDOWNS":
                filtered_energy_rows = [r for r in filtered_energy_rows if r.shutdown_commands_dispatched_count == 0]
            if clean_search:
                needle = clean_search.lower()
                filtered_energy_rows = [
                    r for r in filtered_energy_rows
                    if needle in f"{r.device_id} {r.pc_number} {r.device_name} {r.lab_name}".lower()
                ]

        # Overall utilization & data coverage
        total_active_sec = energy_analytics.active_duration_seconds
        total_idle_sec = energy_analytics.idle_duration_seconds
        total_bg_sec = energy_analytics.background_work_duration_seconds
        total_monitored_sec = total_active_sec + total_idle_sec + total_bg_sec
        avg_util_pct = (
            round(((total_active_sec + total_bg_sec) / total_monitored_sec) * 100.0, 1)
            if total_monitored_sec > 0.0
            else None
        )
        unused_idle_share_pct = (
            round((total_idle_sec / total_monitored_sec) * 100.0, 1)
            if total_monitored_sec > 0.0
            else None
        )

        total_devices_count = len(all_devices)
        evidence_count = len(devices_with_evidence)
        coverage_pct = round((evidence_count / total_devices_count) * 100.0, 1) if total_devices_count > 0 else None

        data_notes: list[str] = []
        if total_devices_count == 0:
            data_notes.append("No active authorized workstations match the current laboratory filter.")
            coverage_status = "NO_DATA"
        else:
            if evidence_count == 0:
                data_notes.append("No workstation telemetry or session activity was recorded during the selected reporting window.")
                coverage_status = "NO_DATA"
            elif fresh_telemetry_count == total_devices_count and fresh_activity_count == total_devices_count and evidence_count == total_devices_count:
                coverage_status = "GOOD"
            elif online_count == 0 or (fresh_telemetry_count == 0 and fresh_activity_count == 0):
                coverage_status = "STALE"
            else:
                coverage_status = "PARTIAL"

            stale_tel = total_devices_count - fresh_telemetry_count
            stale_act = total_devices_count - fresh_activity_count
            if stale_tel > 0:
                data_notes.append(
                    f"{stale_tel} of {total_devices_count} workstations have stale or missing resource telemetry (> {int(TELEMETRY_FRESH_SECONDS)}s); stale CPU/RAM/disk values are omitted."
                )
            if stale_act > 0:
                data_notes.append(
                    f"{stale_act} of {total_devices_count} workstations have stale or missing user input telemetry; classifications fail safe to UNKNOWN/KEEP_ON."
                )
        if avg_util_pct is None:
            data_notes.append("Workstation utilization percentage is Unavailable because zero active/idle duration evidence exists for this window.")
        if rolled_up_evidence_devices:
            data_notes.append(
                f"Historical utilization and energy metrics for {len(rolled_up_evidence_devices)} workstation(s) incorporate hourly usage rollups."
            )
        data_notes.append(energy_analytics.verification_note)

        # Build category-specific trend & breakdown charts from real series/counts
        trend_series: list[ReportTrendPoint] = []
        breakdown_series: list[ReportBreakdownPoint] = []

        if normalized_category == "ALERTS_INCIDENTS":
            bucket_start_ref = resolved_start or (
                min((a.created_at for a in scoped_alerts), default=resolved_end - timedelta(days=1))
            )
            buckets = _bucket_boundaries(bucket_start_ref, resolved_end, normalized_granularity)
            for idx, (b_start, b_end) in enumerate(buckets):
                is_last = idx == len(buckets) - 1
                in_bucket = [
                    a for a in scoped_alerts
                    if (b_start <= a.created_at <= b_end if is_last else b_start <= a.created_at < b_end)
                ]
                trend_series.append(
                    ReportTrendPoint(
                        label=b_start.strftime("%Y-%m" if normalized_granularity == "monthly" else "%Y-%m-%d"),
                        bucket_start=b_start,
                        bucket_end=b_end,
                        primary_value=float(len(in_bucket)),
                        secondary_value=float(sum(1 for a in in_bucket if a.severity == "CRITICAL")),
                        tertiary_value=float(sum(1 for a in in_bucket if a.status == "RESOLVED")),
                    )
                )
            breakdown_series = [
                ReportBreakdownPoint(name="Open", value=sum(1 for a in scoped_alerts if a.status == "OPEN"), tone="red"),
                ReportBreakdownPoint(name="Acknowledged", value=sum(1 for a in scoped_alerts if a.status == "ACKNOWLEDGED"), tone="amber"),
                ReportBreakdownPoint(name="Resolved", value=sum(1 for a in scoped_alerts if a.status == "RESOLVED"), tone="green"),
            ]
        elif normalized_category == "ADMINISTRATIVE_AUDIT":
            bucket_start_ref = resolved_start or (
                min((a.recorded_at for a in scoped_audits), default=resolved_end - timedelta(days=1))
            )
            buckets = _bucket_boundaries(bucket_start_ref, resolved_end, normalized_granularity)
            for idx, (b_start, b_end) in enumerate(buckets):
                is_last = idx == len(buckets) - 1
                in_bucket = [
                    a for a in scoped_audits
                    if (b_start <= a.recorded_at <= b_end if is_last else b_start <= a.recorded_at < b_end)
                ]
                trend_series.append(
                    ReportTrendPoint(
                        label=b_start.strftime("%Y-%m" if normalized_granularity == "monthly" else "%Y-%m-%d"),
                        bucket_start=b_start,
                        bucket_end=b_end,
                        primary_value=float(sum(1 for a in in_bucket if a.result != "DENIED")),
                        secondary_value=float(sum(1 for a in in_bucket if a.result == "DENIED")),
                    )
                )
            breakdown_series = [
                ReportBreakdownPoint(name="Allowed", value=audit_allowed_count, tone="green"),
                ReportBreakdownPoint(name="Denied", value=audit_denied_count, tone="red"),
            ]
        elif normalized_category == "ENERGY_USAGE":
            for pt in energy_analytics.series:
                trend_series.append(
                    ReportTrendPoint(
                        label=pt.label,
                        bucket_start=pt.bucket_start,
                        bucket_end=pt.bucket_end,
                        primary_value=pt.energy_consumed_kwh,
                        secondary_value=pt.estimated_cost,
                    )
                )
            breakdown_series = [
                ReportBreakdownPoint(name="Completed Shutdowns", value=shutdown_counts["completed"], tone="green"),
                ReportBreakdownPoint(name="Cancelled Shutdowns", value=shutdown_counts["cancelled"], tone="amber"),
                ReportBreakdownPoint(name="Failed Shutdowns", value=shutdown_counts["failed"], tone="red"),
                ReportBreakdownPoint(name="Simulated Excluded", value=shutdown_counts["simulated"], tone="slate"),
            ]
        else:
            for pt in energy_analytics.series:
                trend_series.append(
                    ReportTrendPoint(
                        label=pt.label,
                        bucket_start=pt.bucket_start,
                        bucket_end=pt.bucket_end,
                        primary_value=round(pt.active_duration_seconds / 3600.0, 2),
                        secondary_value=round(pt.idle_duration_seconds / 3600.0, 2),
                        tertiary_value=round(pt.background_work_duration_seconds / 3600.0, 2),
                    )
                )
            breakdown_series = [
                ReportBreakdownPoint(name="Active", value=state_counts["ACTIVE"], tone="green"),
                ReportBreakdownPoint(name="Idle", value=state_counts["IDLE"], tone="amber"),
                ReportBreakdownPoint(name="Background Work", value=state_counts["BACKGROUND_WORK"], tone="cyan"),
                ReportBreakdownPoint(name="Likely Unused", value=state_counts["LIKELY_UNUSED"], tone="red"),
                ReportBreakdownPoint(name="Unknown", value=state_counts["UNKNOWN"], tone="purple"),
                ReportBreakdownPoint(name="Offline", value=state_counts["OFFLINE"], tone="slate"),
            ]

        selected_lab_name = labs_by_id[clean_lab_id].name if clean_lab_id and clean_lab_id in labs_by_id else None
        open_alerts_cnt = sum(1 for a in scoped_alerts if a.status == "OPEN")
        ack_alerts_cnt = sum(1 for a in scoped_alerts if a.status == "ACKNOWLEDGED")
        res_alerts_cnt = sum(1 for a in scoped_alerts if a.status == "RESOLVED")
        crit_alerts_cnt = sum(1 for a in scoped_alerts if a.severity == "CRITICAL")
        warn_alerts_cnt = sum(1 for a in scoped_alerts if a.severity in {"WARNING", "HIGH", "MEDIUM"})
        info_alerts_cnt = sum(1 for a in scoped_alerts if a.severity in {"INFO", "LOW"})

        summary = ReportOverviewSummary(
            total_labs=len(accessible_labs),
            total_workstations=total_devices_count,
            online_workstations=online_count,
            offline_workstations=state_counts["OFFLINE"],
            active_workstations=state_counts["ACTIVE"],
            idle_workstations=state_counts["IDLE"],
            background_workstations=state_counts["BACKGROUND_WORK"],
            likely_unused_workstations=state_counts["LIKELY_UNUSED"],
            unknown_workstations=state_counts["UNKNOWN"],
            average_utilization_percent=avg_util_pct,
            active_duration_seconds=round(total_active_sec, 2),
            idle_duration_seconds=round(total_idle_sec, 2),
            background_work_duration_seconds=round(total_bg_sec, 2),
            unused_idle_share_percent=unused_idle_share_pct,
            total_energy_consumed_kwh=energy_analytics.total_energy_consumed_kwh if total_monitored_sec > 0 or energy_analytics.total_energy_consumed_kwh > 0 else (0.0 if total_devices_count > 0 else None),
            idle_energy_consumed_kwh=energy_analytics.idle_energy_consumed_kwh if total_monitored_sec > 0 else (0.0 if total_devices_count > 0 else None),
            total_potential_energy_avoided_kwh=energy_analytics.total_potential_energy_avoided_kwh,
            estimated_consumption_cost=energy_analytics.estimated_cost,
            potential_cost_avoided=energy_analytics.total_potential_cost_avoided,
            co2_avoided_kg=energy_analytics.co2_avoided_kg,
            currency=energy_analytics.assumptions.currency,
            is_energy_estimated=energy_analytics.is_estimated,
            is_energy_measured=energy_analytics.is_energy_measured,
            physically_verified_power_off=energy_analytics.physically_verified_power_off,
            measurement_type=energy_analytics.measurement_type,
            energy_verification_note=energy_analytics.verification_note,
            total_alerts=len(scoped_alerts),
            open_alerts=open_alerts_cnt,
            acknowledged_alerts=ack_alerts_cnt,
            resolved_alerts=res_alerts_cnt,
            critical_alerts=crit_alerts_cnt,
            warning_alerts=warn_alerts_cnt,
            info_alerts=info_alerts_cnt,
            mean_alert_resolution_minutes=(
                round(sum(resolution_durations_min) / len(resolution_durations_min), 1)
                if resolution_durations_min
                else None
            ),
            total_shutdown_events=shutdown_counts["total"],
            completed_shutdown_events=shutdown_counts["completed"],
            cancelled_shutdown_events=shutdown_counts["cancelled"],
            failed_shutdown_events=shutdown_counts["failed"],
            simulated_shutdown_events=shutdown_counts["simulated"],
            active_overrides_count=sum(active_overrides_by_dev.values()),
            enabled_schedules_count=enabled_schedules_count,
            active_policies_count=active_policies_count,
            audit_events_total=len(scoped_audits) if audit_authorized else None,
            audit_events_denied=audit_denied_count if audit_authorized else None,
        )

        return ReportResponse(
            category=normalized_category,
            generated_at=now_utc,
            timezone="UTC",
            reporting_period=reporting_period,
            start_time=resolved_start,
            end_time=resolved_end,
            applied_filters=ReportAppliedFilters(
                category=normalized_category,
                time_range=normalized_range,
                start_time=resolved_start,
                end_time=resolved_end,
                lab_id=clean_lab_id,
                lab_name=selected_lab_name,
                device_id=clean_device_id,
                device_label=selected_device_label,
                granularity=normalized_granularity,
                status_filter=clean_status,
                severity_filter=clean_severity,
                search=clean_search,
            ),
            coverage=ReportDataCoverage(
                total_devices_in_scope=total_devices_count,
                online_devices=online_count,
                offline_devices=max(0, total_devices_count - online_count),
                fresh_telemetry_devices=fresh_telemetry_count,
                stale_or_missing_telemetry_devices=max(0, total_devices_count - fresh_telemetry_count),
                fresh_activity_devices=fresh_activity_count,
                stale_or_missing_activity_devices=max(0, total_devices_count - fresh_activity_count),
                devices_with_period_evidence=evidence_count,
                data_coverage_percent=coverage_pct,
                latest_telemetry_at=latest_telemetry_at,
                latest_activity_at=latest_activity_at,
                freshness_threshold_seconds=int(TELEMETRY_FRESH_SECONDS),
                offline_threshold_seconds=int(heartbeat_timeout),
                coverage_status=coverage_status,
                data_notes=data_notes,
            ),
            summary=summary,
            audit_access=audit_access,
            trend_series=trend_series,
            breakdown_series=breakdown_series,
            workstation_rows=filtered_workstation_rows,
            energy_rows=filtered_energy_rows,
            alert_rows=scoped_alerts,
            audit_rows=scoped_audits,
            assumptions=energy_analytics.assumptions.model_dump(mode="json"),
        )

    @staticmethod
    def _tabular_rows_for_category(report: ReportResponse) -> tuple[list[str], list[list[object]]]:
        cat = report.category
        if cat == "ENERGY_USAGE":
            return (
                [
                    "device_id",
                    "pc_number",
                    "device_name",
                    "lab_name",
                    "energy_consumed_kwh",
                    "estimated_cost",
                    "saved_hours",
                    "potential_energy_avoided_kwh",
                    "co2_avoided_kg",
                    "shutdown_commands_dispatched",
                    "simulated_excluded",
                    "measurement_type",
                ],
                [
                    [
                        r.device_id,
                        r.pc_number,
                        r.device_name,
                        r.lab_name,
                        r.energy_consumed_kwh,
                        r.estimated_cost if r.estimated_cost is not None else "Unavailable",
                        r.saved_hours,
                        r.potential_energy_avoided_kwh,
                        r.co2_avoided_kg if r.co2_avoided_kg is not None else "Unavailable",
                        r.shutdown_commands_dispatched_count,
                        r.simulated_events_count,
                        r.measurement_type,
                    ]
                    for r in report.energy_rows
                ],
            )
        if cat == "ALERTS_INCIDENTS":
            return (
                [
                    "alert_id",
                    "created_at",
                    "severity",
                    "status",
                    "category",
                    "title",
                    "lab_name",
                    "pc_number",
                    "source",
                    "resolved_at",
                ],
                [
                    [
                        r.alert_id,
                        r.created_at.isoformat(),
                        r.severity,
                        r.status,
                        r.category,
                        r.title,
                        r.lab_name or "Unscoped",
                        r.pc_number or r.device_id or "N/A",
                        r.source,
                        r.resolved_at.isoformat() if r.resolved_at else "Unresolved",
                    ]
                    for r in report.alert_rows
                ],
            )
        if cat == "ADMINISTRATIVE_AUDIT":
            return (
                [
                    "event_id",
                    "recorded_at",
                    "admin_username",
                    "admin_role",
                    "resource_type",
                    "resource_id",
                    "lab_name",
                    "result",
                ],
                [
                    [
                        r.event_id,
                        r.recorded_at.isoformat(),
                        r.admin_username or r.admin_id,
                        r.admin_role or "Unknown",
                        r.resource_type,
                        r.resource_id,
                        r.lab_name or r.resource_lab_id,
                        r.result,
                    ]
                    for r in report.audit_rows
                ],
            )
        return (
            [
                "device_id",
                "pc_number",
                "device_name",
                "lab_name",
                "current_state",
                "decision",
                "reason",
                "cpu_percent",
                "memory_percent",
                "disk_percent",
                "utilization_percent",
                "active_duration_seconds",
                "idle_duration_seconds",
                "data_status",
            ],
            [
                [
                    r.device_id,
                    r.pc_number,
                    r.device_name,
                    r.lab_name,
                    r.current_state,
                    r.decision,
                    r.reason,
                    r.cpu_percent if r.cpu_percent is not None else "Unavailable",
                    r.memory_percent if r.memory_percent is not None else "Unavailable",
                    r.disk_percent if r.disk_percent is not None else "Unavailable",
                    r.utilization_percent if r.utilization_percent is not None else "Unavailable",
                    r.active_duration_seconds,
                    r.idle_duration_seconds,
                    r.data_status,
                ]
                for r in report.workstation_rows
            ],
        )

    @classmethod
    def export_csv(cls, report: ReportResponse) -> str:
        s = report.summary
        f = report.applied_filters
        c = report.coverage
        headers, data_rows = cls._tabular_rows_for_category(report)

        rows: list[list[object]] = [
            ["report_category", report.category],
            ["generated_at", report.generated_at.isoformat()],
            ["timezone", report.timezone],
            ["reporting_period", report.reporting_period],
            ["start_time", report.start_time.isoformat() if report.start_time else "All Available History"],
            ["end_time", report.end_time.isoformat()],
            ["lab_id", f.lab_id or "ALL"],
            ["device_id", f.device_id or "ALL"],
            ["status_filter", f.status_filter or "ALL"],
            ["severity_filter", f.severity_filter or "ALL"],
            ["coverage_status", c.coverage_status],
            ["data_coverage_percent", c.data_coverage_percent if c.data_coverage_percent is not None else "Unavailable"],
            ["is_energy_estimated", s.is_energy_estimated],
            ["is_energy_measured", s.is_energy_measured],
            [],
            ["summary_metric", "value", "unit"],
            ["total_workstations", s.total_workstations, "count"],
            ["online_workstations", s.online_workstations, "count"],
            ["idle_workstations", s.idle_workstations, "count"],
            ["likely_unused_workstations", s.likely_unused_workstations, "count"],
            ["average_utilization_percent", s.average_utilization_percent if s.average_utilization_percent is not None else "Unavailable", "%"],
            ["modeled_energy_consumed_kwh", s.total_energy_consumed_kwh if s.total_energy_consumed_kwh is not None else "Unavailable", "kWh (Estimated)"],
            ["potential_energy_avoided_kwh", s.total_potential_energy_avoided_kwh if s.total_potential_energy_avoided_kwh is not None else "Unavailable", "kWh (Estimated)"],
            ["total_alerts", s.total_alerts, "count"],
            ["open_alerts", s.open_alerts, "count"],
            [],
            headers,
            *data_rows,
        ]
        return "\n".join(",".join(_csv_escape(cell) for cell in row) for row in rows)

    @classmethod
    def export_pdf(cls, report: ReportResponse) -> bytes:
        s = report.summary
        f = report.applied_filters
        c = report.coverage
        headers, data_rows = cls._tabular_rows_for_category(report)

        lines: list[tuple[str, bool]] = [
            (f"SmartLab Guardian - {report.category.replace('_', ' ')} Report", True),
            (f"Generated At: {report.generated_at.isoformat()} | Timezone: {report.timezone}", False),
            (
                f"Period: {report.start_time.isoformat() if report.start_time else 'All History'} to {report.end_time.isoformat()}",
                False,
            ),
            (
                f"Filters: Lab={f.lab_id or 'ALL'} | Device={f.device_id or 'ALL'} | Status={f.status_filter or 'ALL'} | Granularity={f.granularity}",
                False,
            ),
            (
                f"Coverage: {c.coverage_status} ({c.data_coverage_percent if c.data_coverage_percent is not None else 'Unavailable'}%) | Fresh Telemetry: {c.fresh_telemetry_devices}/{c.total_devices_in_scope}",
                False,
            ),
            (f"Energy Basis: {s.measurement_type} | Measured Hardware Meter: {'Yes' if s.is_energy_measured else 'No (Model Estimate)'}", False),
            ("", False),
            ("Executive Summary", True),
            (
                f"Workstations: {s.total_workstations} total | {s.online_workstations} online | {s.idle_workstations} idle | {s.likely_unused_workstations} unused",
                False,
            ),
            (
                f"Utilization: {f'{s.average_utilization_percent}%' if s.average_utilization_percent is not None else 'Unavailable'} | Alerts: {s.total_alerts} ({s.critical_alerts} critical, {s.open_alerts} open)",
                False,
            ),
            (
                f"Estimated Energy: {s.total_energy_consumed_kwh if s.total_energy_consumed_kwh is not None else 'Unavailable'} kWh consumed | {s.total_potential_energy_avoided_kwh if s.total_potential_energy_avoided_kwh is not None else 'Unavailable'} kWh avoided",
                False,
            ),
            ("", False),
            ("Detailed Records", True),
            (" | ".join(headers), True),
        ]

        if not data_rows:
            lines.append(("No matching records in the selected period and filter scope.", False))
        else:
            for row in data_rows:
                row_pairs = [f"{col}={val}" for col, val in zip(headers, row)]
                # Group compactly across 2-3 fields per line so words stay intact on PDF rows
                chunk_size = 3
                for idx in range(0, len(row_pairs), chunk_size):
                    prefix = "- " if idx == 0 else "  "
                    lines.append((prefix + " | ".join(row_pairs[idx : idx + chunk_size]), idx == 0))

        return _build_pdf_document(lines)
