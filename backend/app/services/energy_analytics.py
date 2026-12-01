from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..api.auth import require_lab_access
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    Device,
    DeviceSession,
    Lab,
    PCTelemetry,
    ShutdownEvent,
)
from ..schemas.analytics import (
    DeviceEnergyAnalytics,
    EnergyAnalyticsResponse,
    EnergyAssumptions,
    LabEnergyAnalytics,
)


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
        idle_wattage: float = 65.0,
        standby_wattage: float = 2.0,
        tariff_per_kwh: float | None = None,
        currency: str = "INR",
        co2_factor: float | None = 0.82,
    ) -> EnergyAnalyticsResponse:
        # 1. Parameter Validation
        if idle_wattage < 0.0:
            raise HTTPException(status_code=400, detail="idle_wattage cannot be negative")
        if standby_wattage < 0.0:
            raise HTTPException(status_code=400, detail="standby_wattage cannot be negative")
        if standby_wattage > idle_wattage:
            raise HTTPException(status_code=400, detail="standby_wattage cannot exceed idle_wattage")
        if tariff_per_kwh is not None and tariff_per_kwh < 0.0:
            raise HTTPException(status_code=400, detail="tariff_per_kwh cannot be negative")
        if co2_factor is not None and co2_factor < 0.0:
            raise HTTPException(status_code=400, detail="co2_factor cannot be negative")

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
            resolved_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            reporting_period = "today"

        if resolved_start and resolved_start > resolved_end:
            raise HTTPException(status_code=400, detail="start_time must be before end_time")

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

        # 4. Fetch Devices
        device_query = db.query(Device)
        if accessible_lab_ids:
            device_query = device_query.filter(
                (Device.lab_id.in_(accessible_lab_ids)) | (Device.lab_name.in_(accessible_lab_ids))
            )
        else:
            device_query = device_query.filter(False)

        all_devices = device_query.order_by(Device.lab_id, Device.pc_number).all()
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
        telemetry_rows = (
            db.query(PCTelemetry.device_id, PCTelemetry.collected_at)
            .filter(PCTelemetry.device_id.in_(device_ids))
            .order_by(PCTelemetry.collected_at)
            .all()
        ) if device_ids else []
        telemetry_by_dev: dict[str, list[datetime]] = {}
        for dev_id, ts in telemetry_rows:
            telemetry_by_dev.setdefault(dev_id, []).append(_to_utc(ts))

        session_rows = (
            db.query(DeviceSession.device_id, DeviceSession.started_at)
            .filter(DeviceSession.device_id.in_(device_ids))
            .order_by(DeviceSession.started_at)
            .all()
        ) if device_ids else []
        sessions_by_dev: dict[str, list[datetime]] = {}
        for dev_id, ts in session_rows:
            sessions_by_dev.setdefault(dev_id, []).append(_to_utc(ts))

        # 6. Calculate Saved Duration Per Device Using Interval Merging & Period Clipping
        device_analytics_list: list[DeviceEnergyAnalytics] = []
        lab_groups: dict[str, list[DeviceEnergyAnalytics]] = {lid: [] for lid in accessible_lab_ids}

        total_saved_seconds_all = 0.0
        total_confirmed_shutdowns_all = 0
        total_simulated_events_all = 0
        total_incomplete_events_all = 0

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

                dev_confirmed_events.append(ev)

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
                    raw_intervals.append((clipped_start, clipped_end))

            # Strictly merge intervals to prevent double-counting from overlapping events
            merged = merge_intervals(raw_intervals)
            dev_saved_seconds = sum((end - start).total_seconds() for start, end in merged)
            dev_saved_hours = round(dev_saved_seconds / 3600.0, 3)

            # Energy in kWh: (delta_wattage * saved_hours) / 1000
            dev_kwh = round((delta_wattage * dev_saved_hours) / 1000.0, 4)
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

            dev_lab_id = device.lab_id or device.lab_name
            dev_lab_name = (
                accessible_lab_map[device.lab_id].name
                if device.lab_id in accessible_lab_map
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
            )
            device_analytics_list.append(dev_record)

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
                )
            )

        # 8. Overall Aggregates
        total_saved_hours_all = round(total_saved_seconds_all / 3600.0, 3)
        total_kwh_all = round((delta_wattage * total_saved_hours_all) / 1000.0, 4)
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
        )
