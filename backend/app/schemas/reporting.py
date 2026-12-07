from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class ReportAppliedFilters(BaseModel):
    category: str
    time_range: str
    start_time: datetime | None = None
    end_time: datetime | None = None
    lab_id: str | None = None
    lab_name: str | None = None
    device_id: str | None = None
    device_label: str | None = None
    granularity: str = "daily"
    status_filter: str | None = None
    severity_filter: str | None = None
    search: str | None = None


class ReportDataCoverage(BaseModel):
    total_devices_in_scope: int = Field(default=0, ge=0)
    online_devices: int = Field(default=0, ge=0)
    offline_devices: int = Field(default=0, ge=0)
    fresh_telemetry_devices: int = Field(default=0, ge=0)
    stale_or_missing_telemetry_devices: int = Field(default=0, ge=0)
    fresh_activity_devices: int = Field(default=0, ge=0)
    stale_or_missing_activity_devices: int = Field(default=0, ge=0)
    devices_with_period_evidence: int = Field(default=0, ge=0)
    data_coverage_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    latest_telemetry_at: datetime | None = None
    latest_activity_at: datetime | None = None
    freshness_threshold_seconds: int = 120
    offline_threshold_seconds: int = 30
    coverage_status: str = "NO_DATA"
    data_notes: list[str] = Field(default_factory=list)


class ReportOverviewSummary(BaseModel):
    total_labs: int = Field(default=0, ge=0)
    total_workstations: int = Field(default=0, ge=0)
    online_workstations: int = Field(default=0, ge=0)
    offline_workstations: int = Field(default=0, ge=0)
    active_workstations: int = Field(default=0, ge=0)
    idle_workstations: int = Field(default=0, ge=0)
    background_workstations: int = Field(default=0, ge=0)
    likely_unused_workstations: int = Field(default=0, ge=0)
    unknown_workstations: int = Field(default=0, ge=0)
    average_utilization_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)
    unused_idle_share_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    total_energy_consumed_kwh: float | None = Field(default=None, ge=0.0)
    idle_energy_consumed_kwh: float | None = Field(default=None, ge=0.0)
    total_potential_energy_avoided_kwh: float | None = Field(default=None, ge=0.0)
    estimated_consumption_cost: float | None = None
    potential_cost_avoided: float | None = None
    co2_avoided_kg: float | None = None
    currency: str = "INR"
    is_energy_estimated: bool = True
    is_energy_measured: bool = False
    physically_verified_power_off: bool = False
    measurement_type: str = "ESTIMATED"
    energy_verification_note: str = ""
    total_alerts: int = Field(default=0, ge=0)
    open_alerts: int = Field(default=0, ge=0)
    acknowledged_alerts: int = Field(default=0, ge=0)
    resolved_alerts: int = Field(default=0, ge=0)
    critical_alerts: int = Field(default=0, ge=0)
    warning_alerts: int = Field(default=0, ge=0)
    info_alerts: int = Field(default=0, ge=0)
    mean_alert_resolution_minutes: float | None = Field(default=None, ge=0.0)
    total_shutdown_events: int = Field(default=0, ge=0)
    completed_shutdown_events: int = Field(default=0, ge=0)
    cancelled_shutdown_events: int = Field(default=0, ge=0)
    failed_shutdown_events: int = Field(default=0, ge=0)
    simulated_shutdown_events: int = Field(default=0, ge=0)
    active_overrides_count: int = Field(default=0, ge=0)
    enabled_schedules_count: int = Field(default=0, ge=0)
    active_policies_count: int = Field(default=0, ge=0)
    audit_events_total: int | None = None
    audit_events_denied: int | None = None


class ReportAuditAccess(BaseModel):
    authorized: bool
    reason: str | None = None


class ReportTrendPoint(BaseModel):
    label: str
    bucket_start: datetime | None = None
    bucket_end: datetime | None = None
    primary_value: float = 0.0
    secondary_value: float | None = None
    tertiary_value: float | None = None


class ReportBreakdownPoint(BaseModel):
    name: str
    value: int = Field(default=0, ge=0)
    tone: str = "blue"


class ReportWorkstationRow(BaseModel):
    device_id: str
    pc_number: str
    device_name: str
    lab_id: str | None = None
    lab_name: str
    current_state: str
    decision: str
    reason: str
    telemetry_fresh: bool
    activity_fresh: bool
    cpu_percent: float | None = None
    memory_percent: float | None = None
    disk_percent: float | None = None
    idle_seconds: float | None = None
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)
    utilization_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    potential_energy_avoided_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    shutdown_events_count: int = Field(default=0, ge=0)
    simulated_events_count: int = Field(default=0, ge=0)
    active_override_count: int = Field(default=0, ge=0)
    last_seen_at: datetime | None = None
    data_status: str


class ReportEnergyRow(BaseModel):
    device_id: str
    pc_number: str
    device_name: str
    lab_id: str | None = None
    lab_name: str
    energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    saved_hours: float = Field(default=0.0, ge=0.0)
    potential_energy_avoided_kwh: float = Field(default=0.0, ge=0.0)
    potential_cost_avoided: float | None = None
    co2_avoided_kg: float | None = None
    shutdown_commands_dispatched_count: int = Field(default=0, ge=0)
    simulated_events_count: int = Field(default=0, ge=0)
    incomplete_or_failed_events_count: int = Field(default=0, ge=0)
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)
    measurement_type: str = "ESTIMATED"


class ReportAlertRow(BaseModel):
    alert_id: str
    title: str
    severity: str
    category: str
    status: str
    lab_id: str | None = None
    lab_name: str | None = None
    device_id: str | None = None
    pc_number: str | None = None
    source: str
    system_decision: str | None = None
    created_at: datetime
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None


class ReportAuditRow(BaseModel):
    event_id: str
    recorded_at: datetime
    admin_id: str
    admin_username: str | None = None
    admin_role: str | None = None
    resource_type: str
    resource_id: str
    resource_lab_id: str
    lab_name: str | None = None
    result: str


class ReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: str
    generated_at: datetime
    timezone: str = "UTC"
    reporting_period: str
    start_time: datetime | None = None
    end_time: datetime
    applied_filters: ReportAppliedFilters
    coverage: ReportDataCoverage
    summary: ReportOverviewSummary
    audit_access: ReportAuditAccess
    trend_series: list[ReportTrendPoint] = Field(default_factory=list)
    breakdown_series: list[ReportBreakdownPoint] = Field(default_factory=list)
    workstation_rows: list[ReportWorkstationRow] = Field(default_factory=list)
    energy_rows: list[ReportEnergyRow] = Field(default_factory=list)
    alert_rows: list[ReportAlertRow] = Field(default_factory=list)
    audit_rows: list[ReportAuditRow] = Field(default_factory=list)
    assumptions: dict[str, Any] = Field(default_factory=dict)
