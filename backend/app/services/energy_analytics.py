from datetime import datetime, timedelta, timezone
import math
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..api.auth import require_lab_access
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    ApplicationUsage,
    Device,
    DeviceSession,
    Lab,
    PCTelemetry,
    ShutdownEvent,
    WorkstationHourlyUsage,
    WorkstationStateHistory,
)
from ..schemas.analytics import (
    DeviceEnergyAnalytics,
    DeviceEnergyDurationAnalytics,
    EnergyAnalyticsResponse,
    EnergyAssumptions,
    EnergySeriesPoint,
    LabEnergyAnalytics,
)
from .energy_estimation import EnergyDataQualityError, EnergyEstimationService


def _merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Merge overlapping intervals before duration calculations."""
    merged: list[tuple[datetime, datetime]] = []
    for start, end in sorted((start, end) for start, end in intervals if end > start):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    base: list[tuple[datetime, datetime]],
    exclusions: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Subtract exclusions from base intervals."""
    result: list[tuple[datetime, datetime]] = []
    exclusions = _merge_intervals(exclusions)
    for base_start, base_end in _merge_intervals(base):
        cursor = base_start
        for excluded_start, excluded_end in exclusions:
            if excluded_end <= cursor:
                continue
            if excluded_start >= base_end:
                break
            if excluded_start > cursor:
                result.append((cursor, min(excluded_start, base_end)))
            cursor = max(cursor, excluded_end)
            if cursor >= base_end:
                break
        if cursor < base_end:
            result.append((cursor, base_end))
    return _merge_intervals(result)


def _seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    return sum((end - start).total_seconds() for start, end in _merge_intervals(intervals))


def _clip_intervals(
    intervals: list[tuple[datetime, datetime]],
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[datetime, datetime]]:
    clipped = [
        (max(start, window_start), min(end, window_end))
        for start, end in intervals
        if min(end, window_end) > max(start, window_start)
    ]
    return _merge_intervals(clipped)


def _duration_breakdown(
    window_start: datetime,
    window_end: datetime,
    active_intervals: list[tuple[datetime, datetime]],
    background_intervals: list[tuple[datetime, datetime]],
    has_evidence: bool,
) -> tuple[float, float, float]:
    """Apply active > background > idle precedence without overlapping durations."""
    active = _clip_intervals(active_intervals, window_start, window_end)
    background = _subtract_intervals(background_intervals, active)
    background = _clip_intervals(background, window_start, window_end)
    occupied = _merge_intervals(active + background)
    idle: list[tuple[datetime, datetime]] = []
    if has_evidence:
        idle = _subtract_intervals([(window_start, window_end)], occupied)
    active_seconds = _seconds(active)
    background_seconds = _seconds(background)
    idle_seconds = _seconds(idle)
    return active_seconds, idle_seconds, background_seconds


def _has_evidence(
    window_start: datetime,
    window_end: datetime,
    telemetry_times: list[datetime],
    active_intervals: list[tuple[datetime, datetime]],
    background_intervals: list[tuple[datetime, datetime]],
    hourly_intervals: list[tuple[datetime, datetime]] | None = None,
) -> bool:
    if window_end <= window_start:
        return False
    if any(window_start <= timestamp <= window_end for timestamp in telemetry_times):
        return True
    return any(
        max(start, window_start) < min(end, window_end)
        for start, end in active_intervals + background_intervals + (hourly_intervals or [])
    )


def _bucket_boundaries(
    window_start: datetime,
    window_end: datetime,
    granularity: str,
) -> list[tuple[datetime, datetime]]:
    if window_end <= window_start:
        return [(window_start, window_end)]
    boundaries: list[tuple[datetime, datetime]] = []
    cursor = window_start
    while cursor < window_end:
        if granularity == "monthly":
            if cursor.month == 12:
                next_cursor = cursor.replace(year=cursor.year + 1, month=1, day=1)
            else:
                next_cursor = cursor.replace(month=cursor.month + 1, day=1)
        else:
            days = 7 if granularity == "weekly" else 1
            next_cursor = cursor + timedelta(days=days)
        bucket_end = min(next_cursor, window_end)
        boundaries.append((cursor, bucket_end))
        cursor = bucket_end
    return boundaries


def _to_utc(dt: datetime) -> datetime:
    """Ensure datetime has UTC timezone."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Merges overlapping or contiguous 1D time intervals to strictly avoid double counting."""
    if not intervals:
        return []

    # Sort primarily by start time, secondarily by end time
    sorted_intervals = sorted(intervals, key=lambda x: (x[0], x[1]))
    merged: list[tuple[datetime, datetime]] = []

    current_start, current_end = sorted_intervals[0]
    for start, end in sorted_intervals[1:]:
        if start <= current_end:
            # Overlapping or adjacent, extend the current end
            current_end = max(current_end, end)
        else:
            merged.append((current_start, current_end))
            current_start, current_end = start, end

    merged.append((current_start, current_end))
    return merged


def _is_simulated_event(ev: ShutdownEvent) -> bool:
    """Detects whether an event is a simulation, mock run, or test marker."""
    status_str = (ev.status or "").upper()
    reason_str = (ev.reason or "").upper()
    return (
        status_str == "SIMULATED"
        or "SIMULAT" in reason_str
        or "MOCK" in reason_str
        or "MOCK_TEST" in reason_str
    )


class EnergyAnalyticsService:
    """Calculates defensible, explainable energy savings estimates based on confirmed automated shutdowns."""

    @staticmethod
    def calculate_energy_savings(
        db: Session,
        session: AdminSession,
        time_range: str = "today",
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        lab_id: str | None = None,
        device_id: str | None = None,
        granularity: str = "daily",
        idle_wattage: float | None = None,
        standby_wattage: float | None = None,
        tariff_per_kwh: float | None = None,
        currency: str | None = None,
        co2_factor: float | None = 0.82,
    ) -> EnergyAnalyticsResponse:
        # 1. Parameter Validation
        normalized_granularity = (granularity or "daily").strip().lower()
        if normalized_granularity not in {"daily", "weekly", "monthly"}:
            raise HTTPException(status_code=400, detail="granularity must be daily, weekly, or monthly")
        try:
            profile = EnergyEstimationService.get_default_power_profile()
            idle_wattage = profile.idle_watts if idle_wattage is None else idle_wattage
            standby_wattage = profile.sleep_watts if standby_wattage is None else standby_wattage
            for name, value in (
                ("idle_wattage", idle_wattage),
                ("standby_wattage", standby_wattage),
                ("co2_factor", co2_factor),
            ):
                if value is not None and (not math.isfinite(value) or value < 0.0):
                    raise HTTPException(status_code=400, detail=f"{name} must be finite and non-negative")
            tariff = EnergyEstimationService.resolve_tariff(tariff_per_kwh, currency)
        except EnergyDataQualityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if idle_wattage is None or standby_wattage is None:
            raise HTTPException(status_code=500, detail="Power profile is unavailable")
        active_wattage = profile.active_watts
        tariff_per_kwh = tariff.rate_per_kwh if tariff is not None else None
        currency = tariff.currency if tariff is not None else (currency or "INR").strip().upper()
        if standby_wattage > idle_wattage:
            raise HTTPException(status_code=400, detail="standby_wattage cannot exceed idle_wattage")

        delta_wattage = max(0.0, idle_wattage - standby_wattage)

        # 2. Time Range Resolution
        now_utc = datetime.now(timezone.utc)
        resolved_start: datetime | None = None
        resolved_end: datetime = _to_utc(end_time) if end_time else now_utc

        if start_time:
            resolved_start = _to_utc(start_time)
            reporting_period = "custom"
        elif time_range == "today":
            resolved_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            reporting_period = "today"
        elif time_range == "week":
            resolved_start = now_utc - timedelta(days=7)
            reporting_period = "this_week"
        elif time_range == "month":
            resolved_start = now_utc - timedelta(days=30)
            reporting_period = "this_month"
        elif time_range == "all":
            resolved_start = None
            reporting_period = "all_time"
        else:
            raise HTTPException(status_code=400, detail="time_range must be today, week, month, or all")

        if resolved_start and resolved_start > resolved_end:
            raise HTTPException(status_code=400, detail="start_time must be before end_time")
        if resolved_end > now_utc:
            raise HTTPException(status_code=400, detail="end_time cannot be in the future")

        # 3. Role-Based Lab Access Scoping
        if session.role == "SUPER_ADMIN":
            accessible_labs = db.query(Lab).filter(Lab.active.is_(True)).all()
            accessible_lab_map = {lab.lab_id: lab for lab in accessible_labs}
            if lab_id:
                target_lab = db.get(Lab, lab_id)
                if target_lab is None:
                    raise HTTPException(status_code=404, detail="Laboratory not found")
                accessible_lab_map = {target_lab.lab_id: target_lab}
        elif session.role in {"LAB_ADMIN", "FACULTY"}:
            if lab_id:
                target_lab = db.get(Lab, lab_id)
                if target_lab is None:
                    raise HTTPException(status_code=404, detail="Laboratory not found")
                require_lab_access(session, lab_id, db, resource_type="LAB", resource_id=lab_id)
                accessible_lab_map = {lab_id: target_lab}
            else:
                assigned_ids = [
                    row[0]
                    for row in db.query(AdminLabAssignment.lab_id)
                    .filter_by(admin_id=session.admin_id, active=True)
                    .all()
                ]
                accessible_labs = db.query(Lab).filter(Lab.lab_id.in_(assigned_ids)).all() if assigned_ids else []
                accessible_lab_map = {lab.lab_id: lab for lab in accessible_labs}
        else:
            raise HTTPException(status_code=403, detail="Insufficient role")

        accessible_lab_ids = list(accessible_lab_map.keys())
        accessible_lab_name_map = {lab.name: lab.lab_id for lab in accessible_lab_map.values()}
        accessible_lab_keys = list(dict.fromkeys([*accessible_lab_ids, *accessible_lab_name_map.keys()]))

        # 4. Fetch Devices
        device_query = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
        )
        if accessible_lab_keys:
            device_query = device_query.filter(
                (Device.lab_id.in_(accessible_lab_ids)) | (Device.lab_name.in_(accessible_lab_keys))
            )
        else:
            device_query = device_query.filter(False)

        all_devices = device_query.order_by(Device.lab_id, Device.pc_number).all()
        if device_id:
            target_device = db.get(Device, device_id)
            if (
                target_device is None
                or target_device.device_id == "WEB_DASHBOARD"
                or target_device.decommissioned_at is not None
            ):
                if session.role == "SUPER_ADMIN":
                    raise HTTPException(status_code=404, detail="Device not found")
                raise HTTPException(status_code=403, detail="Laboratory access denied")
            target_lab_id = target_device.lab_id
            if target_lab_id is None:
                resolved_lab = db.get(Lab, target_device.lab_name) or db.query(Lab).filter_by(name=target_device.lab_name).first()
                target_lab_id = resolved_lab.lab_id if resolved_lab is not None else target_device.lab_name
            if session.role != "SUPER_ADMIN":
                require_lab_access(
                    session,
                    target_lab_id,
                    db,
                    resource_type="ENERGY_ANALYTICS",
                    resource_id=target_device.device_id,
                )
            if lab_id is not None and target_lab_id not in accessible_lab_ids:
                raise HTTPException(status_code=400, detail="device_id does not belong to the selected lab")
            all_devices = [target_device]
        total_workstations_count = len(all_devices)

        # 5. Fetch Candidate Shutdown Events (include boundary crossing window)
        max_duration_per_event = timedelta(hours=12.0)
        device_ids = [d.device_id for d in all_devices]

        event_query = db.query(ShutdownEvent).filter(
            ShutdownEvent.executed_at.is_not(None),
        )

        if device_ids:
            event_query = event_query.filter(ShutdownEvent.device_id.in_(device_ids))
        else:
            event_query = event_query.filter(False)

        query_start = (resolved_start - max_duration_per_event) if resolved_start else None
        if query_start:
            event_query = event_query.filter(ShutdownEvent.executed_at >= query_start)
        if resolved_end:
            event_query = event_query.filter(ShutdownEvent.executed_at <= resolved_end)

        candidate_events = event_query.order_by(ShutdownEvent.device_id, ShutdownEvent.executed_at).all()

        # Group events by device_id
        events_by_device: dict[str, list[ShutdownEvent]] = {d.device_id: [] for d in all_devices}
        for ev in candidate_events:
            events_by_device.setdefault(ev.device_id, []).append(ev)

        # Pre-fetch telemetry and sessions to find the wake/activity time after each shutdown
        telemetry_query = (
            db.query(PCTelemetry.device_id, PCTelemetry.collected_at)
            .filter(
                PCTelemetry.device_id.in_(device_ids),
                PCTelemetry.collected_at <= resolved_end,
            )
        ) if device_ids else None
        if telemetry_query is not None and query_start is not None:
            telemetry_query = telemetry_query.filter(PCTelemetry.collected_at >= query_start)
        telemetry_rows = (
            telemetry_query.order_by(PCTelemetry.collected_at).all()
            if telemetry_query is not None
            else []
        )
        telemetry_by_dev: dict[str, list[datetime]] = {}
        raw_telemetry_hours: set[tuple[str, datetime]] = set()
        for dev_id, ts in telemetry_rows:
            ts_utc = _to_utc(ts)
            telemetry_by_dev.setdefault(dev_id, []).append(ts_utc)
            raw_telemetry_hours.add((dev_id, ts_utc.replace(minute=0, second=0, microsecond=0)))

        hourly_query = (
            db.query(WorkstationHourlyUsage)
            .filter(
                WorkstationHourlyUsage.device_id.in_(device_ids),
                WorkstationHourlyUsage.hour_start <= resolved_end,
            )
        ) if device_ids else None
        if hourly_query is not None and query_start is not None:
            hourly_query = hourly_query.filter(
                WorkstationHourlyUsage.hour_start >= query_start.replace(minute=0, second=0, microsecond=0)
            )
        hourly_rows = (
            hourly_query.order_by(WorkstationHourlyUsage.hour_start).all()
            if hourly_query is not None
            else []
        )
        hourly_evidence_by_dev: dict[str, list[tuple[datetime, datetime]]] = {}
        hourly_time_markers_by_dev: dict[str, list[datetime]] = {}
        non_overlapping_hourly_rows: list[tuple[WorkstationHourlyUsage, datetime, datetime]] = []
        for h_row in hourly_rows:
            h_start = _to_utc(h_row.hour_start).replace(minute=0, second=0, microsecond=0)
            if (h_row.device_id, h_start) in raw_telemetry_hours:
                continue
            if (h_row.telemetry_samples or 0) <= 0 and (h_row.activity_samples or 0) <= 0:
                continue
            h_end = min(h_start + timedelta(hours=1), resolved_end)
            if h_end <= h_start:
                h_end = h_start + timedelta(seconds=1)
            hourly_evidence_by_dev.setdefault(h_row.device_id, []).append((h_start, h_end))
            hourly_time_markers_by_dev.setdefault(h_row.device_id, []).append(h_start)
            if (h_row.telemetry_samples or 0) > 0:
                telemetry_by_dev.setdefault(h_row.device_id, []).append(h_start)
            non_overlapping_hourly_rows.append((h_row, h_start, h_end))

        for ts_list in telemetry_by_dev.values():
            ts_list.sort()

        session_query = (
            db.query(DeviceSession.device_id, DeviceSession.started_at)
            .filter(
                DeviceSession.device_id.in_(device_ids),
                DeviceSession.started_at <= resolved_end,
            )
        ) if device_ids else None
        if session_query is not None and query_start is not None:
            session_query = session_query.filter(DeviceSession.started_at >= query_start)
        session_rows = (
            session_query.order_by(DeviceSession.started_at).all()
            if session_query is not None
            else []
        )
        sessions_by_dev: dict[str, list[datetime]] = {}
        for dev_id, ts in session_rows:
            sessions_by_dev.setdefault(dev_id, []).append(_to_utc(ts))

        application_query = (
            db.query(
                ApplicationUsage.device_id,
                ApplicationUsage.started_at,
                ApplicationUsage.ended_at,
            )
            .filter(
                ApplicationUsage.device_id.in_(device_ids),
                ApplicationUsage.started_at < resolved_end,
            )
        ) if device_ids else None
        if application_query is not None and resolved_start is not None:
            application_query = application_query.filter(
                or_(
                    ApplicationUsage.ended_at.is_(None),
                    ApplicationUsage.ended_at > resolved_start,
                )
            )
        application_rows = (
            application_query.order_by(ApplicationUsage.started_at).all()
            if application_query is not None
            else []
        )

        application_by_dev: dict[str, list[tuple[datetime, datetime]]] = {}
        for dev_id, started_at, ended_at in application_rows:
            if started_at is None:
                continue
            start = _to_utc(started_at)
            end = _to_utc(ended_at) if ended_at is not None else resolved_end
            application_by_dev.setdefault(dev_id, []).append((start, end))

        session_interval_query = (
            db.query(
                DeviceSession.device_id,
                DeviceSession.started_at,
                DeviceSession.ended_at,
            )
            .filter(
                DeviceSession.device_id.in_(device_ids),
                DeviceSession.started_at < resolved_end,
            )
        ) if device_ids else None
        if session_interval_query is not None and resolved_start is not None:
            session_interval_query = session_interval_query.filter(
                or_(
                    DeviceSession.ended_at.is_(None),
                    DeviceSession.ended_at > resolved_start,
                )
            )
        session_interval_rows = (
            session_interval_query.order_by(DeviceSession.started_at).all()
            if session_interval_query is not None
            else []
        )

        active_by_dev: dict[str, list[tuple[datetime, datetime]]] = {}
        for dev_id, started_at, ended_at in session_interval_rows:
            if started_at is None:
                continue
            start = _to_utc(started_at)
            end = _to_utc(ended_at) if ended_at is not None else resolved_end
            active_by_dev.setdefault(dev_id, []).append((start, end))

        for h_row, h_start, h_end in non_overlapping_hourly_rows:
            if (h_row.activity_samples or 0) <= 0 or (h_row.active_samples or 0) <= 0:
                continue
            existing_intervals = (
                active_by_dev.get(h_row.device_id, []) + application_by_dev.get(h_row.device_id, [])
            )
            if _clip_intervals(existing_intervals, h_start, h_end):
                continue
            active_ratio = min(1.0, max(0.0, float(h_row.active_samples) / float(h_row.activity_samples)))
            active_span = (h_end - h_start) * active_ratio
            if active_span.total_seconds() > 0:
                active_by_dev.setdefault(h_row.device_id, []).append((h_start, h_start + active_span))

        # 6. Calculate Saved Duration Per Device Using Interval Merging & Period Clipping
        device_analytics_list: list[DeviceEnergyAnalytics] = []
        lab_groups: dict[str, list[DeviceEnergyAnalytics]] = {lid: [] for lid in accessible_lab_ids}

        total_saved_seconds_all = 0.0
        total_confirmed_shutdowns_all = 0
        total_simulated_events_all = 0
        total_incomplete_events_all = 0
        duration_device_list: list[DeviceEnergyDurationAnalytics] = []
        duration_lab_totals: dict[str, dict[str, float]] = {}
        total_consumed_kwh_all = 0.0
        total_active_seconds_all = 0.0
        total_idle_seconds_all = 0.0
        total_background_seconds_all = 0.0

        for device in all_devices:
            dev_events = events_by_device.get(device.device_id, [])
            raw_intervals: list[tuple[datetime, datetime]] = []

            dev_telemetry_times = telemetry_by_dev.get(device.device_id, [])
            dev_session_times = sessions_by_dev.get(device.device_id, [])

            dev_confirmed_events: list[ShutdownEvent] = []
            dev_simulated_count = 0
            dev_incomplete_count = 0

            for ev in dev_events:
                if not ev.executed_at:
                    if (ev.status or "").upper() in ("CANCELLED", "FAILED", "CANDIDATE", "WARNING", "COUNTDOWN"):
                        dev_incomplete_count += 1
                    continue

                # Check if simulated or mock
                if _is_simulated_event(ev):
                    dev_simulated_count += 1
                    continue

                # Track incomplete attempts or failed dispatches
                status_str = (ev.status or "").upper()
                if status_str in ("EXECUTING", "FAILED", "CANCELLED"):
                    dev_incomplete_count += 1
                    continue

                if status_str not in ("COMPLETED", "EXECUTED"):
                    continue

                start_dt = _to_utc(ev.executed_at)
                # Discard future timestamps
                if start_dt > now_utc:
                    continue

                # Determine when the workstation was next observed active
                next_active_candidates: list[datetime] = []
                for t in dev_telemetry_times:
                    if t > start_dt + timedelta(seconds=60):  # allow 60s for shutdown completion
                        next_active_candidates.append(t)
                        break

                for s in dev_session_times:
                    if s > start_dt + timedelta(seconds=60):
                        next_active_candidates.append(s)
                        break

                if next_active_candidates:
                    end_dt = min(next_active_candidates)
                else:
                    # If wake is unconfirmed, cap at bounded duration
                    end_dt = start_dt + max_duration_per_event

                # Never extend beyond current time (cannot save energy in the future)
                end_dt = min(end_dt, now_utc)

                # Clip interval to reporting period [resolved_start, resolved_end]
                clipped_start = max(start_dt, resolved_start) if resolved_start else start_dt
                clipped_end = min(end_dt, resolved_end)

                if clipped_end > clipped_start:
                    dev_confirmed_events.append(ev)
                    raw_intervals.append((clipped_start, clipped_end))

            # Strictly merge intervals to prevent double-counting from overlapping events
            merged = merge_intervals(raw_intervals)
            dev_saved_seconds = sum((end - start).total_seconds() for start, end in merged)
            dev_saved_hours = round(dev_saved_seconds / 3600.0, 3)

            evidence_times = (
                dev_telemetry_times
                + dev_session_times
                + hourly_time_markers_by_dev.get(device.device_id, [])
                + [start for start, _ in application_by_dev.get(device.device_id, [])]
                + [end for _, end in application_by_dev.get(device.device_id, [])]
            )
            window_start = resolved_start
            if window_start is None:
                window_start = min(evidence_times) if evidence_times else now_utc - timedelta(days=1)
            window_start = max(window_start, now_utc - timedelta(days=3650))
            window_end = resolved_end
            if window_end < window_start:
                window_end = window_start

            active_intervals = active_by_dev.get(device.device_id, [])
            background_intervals = application_by_dev.get(device.device_id, [])
            active_seconds, idle_seconds, background_seconds = _duration_breakdown(
                window_start,
                window_end,
                active_intervals,
                background_intervals,
                has_evidence=_has_evidence(
                    window_start,
                    window_end,
                    dev_telemetry_times,
                    active_intervals,
                    background_intervals,
                    hourly_intervals=hourly_evidence_by_dev.get(device.device_id, []),
                ),
            )
            active_kwh = (active_wattage * active_seconds) / 3_600_000.0
            idle_kwh = (idle_wattage * idle_seconds) / 3_600_000.0
            background_kwh = (active_wattage * background_seconds) / 3_600_000.0
            dev_consumed_kwh = round(active_kwh + idle_kwh + background_kwh, 4)
            dev_consumed_cost = (
                round(dev_consumed_kwh * tariff_per_kwh, 2)
                if tariff_per_kwh is not None
                else None
            )

            total_active_seconds_all += active_seconds
            total_idle_seconds_all += idle_seconds
            total_background_seconds_all += background_seconds
            total_consumed_kwh_all += dev_consumed_kwh

            # Energy in kWh: (delta_wattage * saved_hours) / 1000
            dev_kwh = round((delta_wattage * dev_saved_seconds) / 3_600_000.0, 4)
            dev_cost = (
                round(dev_kwh * tariff_per_kwh, 2)
                if (tariff_per_kwh is not None and dev_kwh > 0.0)
                else (0.0 if tariff_per_kwh is not None else None)
            )
            dev_co2 = round(dev_kwh * co2_factor, 3) if co2_factor is not None else None

            total_saved_seconds_all += dev_saved_seconds
            total_confirmed_shutdowns_all += len(dev_confirmed_events)
            total_simulated_events_all += dev_simulated_count
            total_incomplete_events_all += dev_incomplete_count

            dev_lab_id = device.lab_id or accessible_lab_name_map.get(device.lab_name, device.lab_name)
            dev_lab_name = (
                accessible_lab_map[dev_lab_id].name
                if dev_lab_id in accessible_lab_map
                else device.lab_name
            )

            dev_record = DeviceEnergyAnalytics(
                device_id=device.device_id,
                pc_number=device.pc_number,
                device_name=device.device_name,
                lab_id=device.lab_id,
                lab_name=dev_lab_name,
                shutdown_commands_dispatched_count=len(dev_confirmed_events),
                shutdown_events_count=len(dev_confirmed_events),
                simulated_events_count=dev_simulated_count,
                incomplete_or_failed_events_count=dev_incomplete_count,
                saved_hours=dev_saved_hours,
                potential_energy_avoided_kwh=dev_kwh,
                energy_saved_kwh=dev_kwh,
                potential_cost_avoided=dev_cost,
                cost_saved=dev_cost,
                co2_avoided_kg=dev_co2,
                measurement_type="ESTIMATED",
                energy_metric_type="ESTIMATED_POTENTIAL_AVOIDED",
                physically_verified_power_off=False,
                is_energy_measured=False,
                energy_consumed_kwh=dev_consumed_kwh,
                estimated_cost=dev_consumed_cost,
                active_duration_seconds=round(active_seconds, 3),
                idle_duration_seconds=round(idle_seconds, 3),
                background_work_duration_seconds=round(background_seconds, 3),
            )
            device_analytics_list.append(dev_record)
            duration_device_list.append(
                DeviceEnergyDurationAnalytics(
                    device_id=device.device_id,
                    pc_number=device.pc_number,
                    device_name=device.device_name,
                    lab_id=device.lab_id,
                    lab_name=dev_lab_name,
                    start_time=window_start,
                    end_time=window_end,
                    energy_consumed_kwh=dev_consumed_kwh,
                    estimated_cost=dev_consumed_cost,
                    active_duration_seconds=round(active_seconds, 3),
                    idle_duration_seconds=round(idle_seconds, 3),
                    background_work_duration_seconds=round(background_seconds, 3),
                    measurement_type="ESTIMATED",
                )
            )
            duration_lab_totals.setdefault(dev_lab_id, {
                "energy_consumed_kwh": 0.0,
                "active_duration_seconds": 0.0,
                "idle_duration_seconds": 0.0,
                "background_work_duration_seconds": 0.0,
            })
            lab_duration = duration_lab_totals[dev_lab_id]
            lab_duration["energy_consumed_kwh"] += dev_consumed_kwh
            lab_duration["active_duration_seconds"] += active_seconds
            lab_duration["idle_duration_seconds"] += idle_seconds
            lab_duration["background_work_duration_seconds"] += background_seconds

            if dev_lab_id in lab_groups:
                lab_groups[dev_lab_id].append(dev_record)

        # 7. Aggregate by Laboratory
        labs_analytics_list: list[LabEnergyAnalytics] = []
        for lab_id_key, lab_obj in accessible_lab_map.items():
            lab_workstations = lab_groups.get(lab_id_key, [])
            lab_dispatched_count = sum(w.shutdown_commands_dispatched_count for w in lab_workstations)
            lab_simulated_count = sum(w.simulated_events_count for w in lab_workstations)
            lab_incomplete_count = sum(w.incomplete_or_failed_events_count for w in lab_workstations)
            lab_saved_hours = round(sum(w.saved_hours for w in lab_workstations), 3)
            lab_kwh = round(sum(w.potential_energy_avoided_kwh for w in lab_workstations), 4)
            lab_cost = (
                round(sum(w.potential_cost_avoided for w in lab_workstations if w.potential_cost_avoided is not None), 2)
                if tariff_per_kwh is not None
                else None
            )
            lab_co2 = (
                round(sum(w.co2_avoided_kg for w in lab_workstations if w.co2_avoided_kg is not None), 3)
                if co2_factor is not None
                else None
            )
            lab_duration = duration_lab_totals.get(lab_id_key, {})
            lab_consumed_kwh = round(lab_duration.get("energy_consumed_kwh", 0.0), 4)
            lab_consumed_cost = (
                round(lab_consumed_kwh * tariff_per_kwh, 2)
                if tariff_per_kwh is not None
                else None
            )

            labs_analytics_list.append(
                LabEnergyAnalytics(
                    lab_id=lab_id_key,
                    lab_name=lab_obj.name,
                    total_devices=len(lab_workstations),
                    shutdown_commands_dispatched_count=lab_dispatched_count,
                    shutdown_events_count=lab_dispatched_count,
                    simulated_events_count=lab_simulated_count,
                    incomplete_or_failed_events_count=lab_incomplete_count,
                    saved_hours=lab_saved_hours,
                    potential_energy_avoided_kwh=lab_kwh,
                    energy_saved_kwh=lab_kwh,
                    potential_cost_avoided=lab_cost,
                    cost_saved=lab_cost,
                    co2_avoided_kg=lab_co2,
                    workstations=lab_workstations,
                    energy_consumed_kwh=lab_consumed_kwh,
                    estimated_cost=lab_consumed_cost,
                    active_duration_seconds=round(lab_duration.get("active_duration_seconds", 0.0), 3),
                    idle_duration_seconds=round(lab_duration.get("idle_duration_seconds", 0.0), 3),
                    background_work_duration_seconds=round(
                        lab_duration.get("background_work_duration_seconds", 0.0),
                        3,
                    ),
                )
            )

        # 8. Overall Aggregates
        total_saved_hours_all = round(total_saved_seconds_all / 3600.0, 3)
        total_kwh_all = round((delta_wattage * total_saved_seconds_all) / 3_600_000.0, 4)
        total_cost_all = (
            round(total_kwh_all * tariff_per_kwh, 2)
            if tariff_per_kwh is not None
            else None
        )
        total_co2_all = round(total_kwh_all * co2_factor, 3) if co2_factor is not None else None

        # Document CO2 factor source metadata
        if co2_factor is None:
            co2_ref = None
            co2_ver = None
            co2_yr = None
            co2_type = None
            co2_res = None
            co2_url = None
        elif abs(co2_factor - 0.82) < 0.001 or abs(co2_factor - 0.823) < 0.001:
            co2_ref = (
                "Central Electricity Authority (CEA), Ministry of Power, Govt of India: "
                "CO2 Baseline Database for the Indian Power Sector, Version 19.0 (FY 2022-23), User Guide Table 1. "
                "Weighted Average Emission Rate for National Grid excluding RES (0.823 tCO2/MWh, rounded to 0.82 kg CO2/kWh)."
            )
            co2_ver = "Version 19.0"
            co2_yr = "FY 2022-23 (Published December 2023 / Guide January 2024)"
            co2_type = "Weighted Average Emission Rate (excluding renewable energy sources / RES)"
            co2_res = False
            co2_url = "https://cea.nic.in/wp-content/uploads/baseline/2024/01/User_Guide__Version_19.0.pdf"
        elif abs(co2_factor - 0.716) < 0.001:
            co2_ref = (
                "Central Electricity Authority (CEA), Ministry of Power, Govt of India: "
                "CO2 Baseline Database for the Indian Power Sector, Version 19.0 (FY 2022-23), User Guide Table 1. "
                "Weighted Average Emission Rate for National Grid including RES and captive generation (0.716 tCO2/MWh = 0.716 kg CO2/kWh)."
            )
            co2_ver = "Version 19.0"
            co2_yr = "FY 2022-23 (Published December 2023 / Guide January 2024)"
            co2_type = "Weighted Average Grid Emission Rate (including renewable energy sources / RES)"
            co2_res = True
            co2_url = "https://cea.nic.in/wp-content/uploads/baseline/2024/01/User_Guide__Version_19.0.pdf"
        elif abs(co2_factor - 0.919) < 0.001:
            co2_ref = (
                "Central Electricity Authority (CEA), Ministry of Power, Govt of India: "
                "CO2 Baseline Database for the Indian Power Sector, Version 19.0 (FY 2022-23), User Guide Table 1. "
                "Default Combined Margin (50% Operating Margin / 50% Build Margin) (0.919 tCO2/MWh = 0.919 kg CO2/kWh)."
            )
            co2_ver = "Version 19.0"
            co2_yr = "FY 2022-23 (Published December 2023 / Guide January 2024)"
            co2_type = "Combined Margin (CM) grid baseline (50% Operating Margin / 50% Build Margin)"
            co2_res = True
            co2_url = "https://cea.nic.in/wp-content/uploads/baseline/2024/01/User_Guide__Version_19.0.pdf"
        else:
            co2_ref = f"User-configured custom emission factor ({co2_factor} kg CO2/kWh)"
            co2_ver = "Custom / User-configured"
            co2_yr = "User-configured"
            co2_type = "User-configured factor"
            co2_res = None
            co2_url = "https://cea.nic.in/wp-content/uploads/baseline/2024/01/User_Guide__Version_19.0.pdf"

        assumptions = EnergyAssumptions(
            active_wattage=active_wattage,
            idle_wattage=idle_wattage,
            standby_wattage=standby_wattage,
            delta_wattage=delta_wattage,
            tariff_per_kwh=tariff_per_kwh,
            currency=currency,
            co2_factor_kg_per_kwh=co2_factor,
            co2_source_reference=co2_ref,
            co2_database_version=co2_ver,
            co2_reporting_year=co2_yr,
            co2_metric_type=co2_type,
            co2_includes_renewables=co2_res,
            co2_official_url=co2_url,
        )

        overall_start = resolved_start
        if overall_start is None:
            start_candidates = [
                item.start_time
                for item in duration_device_list
                if item.start_time is not None
            ]
            overall_start = min(start_candidates) if start_candidates else now_utc - timedelta(days=1)
        if overall_start > resolved_end:
            overall_start = resolved_end

        series_points: list[EnergySeriesPoint] = []
        for bucket_start, bucket_end in _bucket_boundaries(
            overall_start,
            resolved_end,
            normalized_granularity,
        ):
            bucket_active = 0.0
            bucket_idle = 0.0
            bucket_background = 0.0
            for device in all_devices:
                evidence_times = (
                    telemetry_by_dev.get(device.device_id, [])
                    + sessions_by_dev.get(device.device_id, [])
                    + [
                        start
                        for start, _ in application_by_dev.get(device.device_id, [])
                    ]
                )
                a, i, b = _duration_breakdown(
                    bucket_start,
                    bucket_end,
                    active_by_dev.get(device.device_id, []),
                    application_by_dev.get(device.device_id, []),
                    has_evidence=_has_evidence(
                        bucket_start,
                        bucket_end,
                        telemetry_by_dev.get(device.device_id, []),
                        active_by_dev.get(device.device_id, []),
                        application_by_dev.get(device.device_id, []),
                        hourly_intervals=hourly_evidence_by_dev.get(device.device_id, []),
                    ),
                )
                bucket_active += a
                bucket_idle += i
                bucket_background += b

            bucket_kwh = round(
                (
                    active_wattage * bucket_active
                    + idle_wattage * bucket_idle
                    + active_wattage * bucket_background
                )
                / 3_600_000.0,
                4,
            )
            bucket_cost = (
                round(bucket_kwh * tariff_per_kwh, 2)
                if tariff_per_kwh is not None
                else None
            )
            if normalized_granularity == "monthly":
                label = bucket_start.strftime("%Y-%m")
            elif normalized_granularity == "weekly":
                label = bucket_start.strftime("%Y-%m-%d")
            else:
                label = bucket_start.strftime("%Y-%m-%d")
            series_points.append(
                EnergySeriesPoint(
                    bucket_start=bucket_start,
                    bucket_end=bucket_end,
                    label=label,
                    energy_consumed_kwh=bucket_kwh,
                    estimated_cost=bucket_cost,
                    active_duration_seconds=round(bucket_active, 3),
                    idle_duration_seconds=round(bucket_idle, 3),
                    background_work_duration_seconds=round(bucket_background, 3),
                )
            )

        active_devices = sum(
            1
            for item in duration_device_list
            if item.active_duration_seconds > 0.0
            or (item.idle_duration_seconds + item.background_work_duration_seconds) > 0.0
        )
        idle_energy_kwh = round(
            (idle_wattage * total_idle_seconds_all) / 3_600_000.0,
            4,
        )
        average_consumption = (
            round(total_consumed_kwh_all / len(duration_device_list), 4)
            if duration_device_list
            else 0.0
        )
        estimated_cost = (
            round(total_consumed_kwh_all * tariff_per_kwh, 2)
            if tariff_per_kwh is not None
            else None
        )

        return EnergyAnalyticsResponse(
            reporting_period=reporting_period,
            start_time=resolved_start,
            end_time=resolved_end,
            is_estimated=True,
            measurement_type="ESTIMATED",
            energy_metric_type="ESTIMATED_POTENTIAL_AVOIDED",
            physically_verified_power_off=False,
            is_energy_measured=False,
            verification_status="COMMAND_DISPATCHED_ESTIMATE",
            assumptions=assumptions,
            total_labs=len(labs_analytics_list),
            total_workstations=total_workstations_count,
            total_shutdown_commands_dispatched=total_confirmed_shutdowns_all,
            total_shutdown_events=total_confirmed_shutdowns_all,
            simulated_events_count=total_simulated_events_all,
            incomplete_or_failed_events_count=total_incomplete_events_all,
            total_saved_hours=total_saved_hours_all,
            total_potential_energy_avoided_kwh=total_kwh_all,
            total_energy_saved_kwh=total_kwh_all,
            total_potential_cost_avoided=total_cost_all,
            total_cost_saved=total_cost_all,
            co2_avoided_kg=total_co2_all,
            labs=labs_analytics_list,
            total_energy_consumed_kwh=round(total_consumed_kwh_all, 4),
            estimated_cost=estimated_cost,
            active_devices=active_devices,
            average_consumption_kwh_per_device=average_consumption,
            idle_energy_consumed_kwh=idle_energy_kwh,
            active_duration_seconds=round(total_active_seconds_all, 3),
            idle_duration_seconds=round(total_idle_seconds_all, 3),
            background_work_duration_seconds=round(total_background_seconds_all, 3),
            granularity=normalized_granularity,
            series=series_points,
            devices=duration_device_list,
        )
