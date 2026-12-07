from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class EnergySeriesPoint(BaseModel):
    bucket_start: datetime
    bucket_end: datetime
    label: str
    energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)


class DeviceEnergyDurationAnalytics(BaseModel):
    device_id: str
    pc_number: str
    device_name: str
    lab_id: str | None = None
    lab_name: str
    start_time: datetime | None = None
    end_time: datetime | None = None
    energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)
    measurement_type: str = "ESTIMATED"


class EnergyAssumptions(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    active_wattage: float = Field(ge=0.0, description="Estimated power draw for active and background intervals (Watts)")
    idle_wattage: float = Field(ge=0.0, description="Estimated power draw of workstation when idle (Watts)")
    standby_wattage: float = Field(ge=0.0, description="Estimated power draw of workstation in shutdown/standby state (Watts)")
    delta_wattage: float = Field(ge=0.0, description="Avoided power draw when powered down (idle - standby) (Watts)")
    tariff_per_kwh: float | None = Field(default=None, ge=0.0, description="Electricity price per kWh (None if unconfigured)")
    currency: str = Field(default="INR", description="Currency symbol or ISO code (defaults to INR)")
    co2_factor_kg_per_kwh: float | None = Field(default=0.82, ge=0.0, description="Grid emission factor (kg CO2 per kWh)")
    co2_source_reference: str | None = Field(
        default="Central Electricity Authority (CEA), Ministry of Power, Govt of India: CO2 Baseline Database for the Indian Power Sector, Version 19.0 (FY 2022-23), User Guide Table 1. Weighted Average Emission Rate for National Grid excluding RES (0.823 tCO2/MWh, rounded to 0.82 kg CO2/kWh).",
        description="Authoritative source and methodology reference for emission factor",
    )
    co2_database_version: str | None = Field(
        default="Version 19.0",
        description="Official database edition/version",
    )
    co2_reporting_year: str | None = Field(
        default="FY 2022-23 (Published December 2023 / Guide January 2024)",
        description="Reporting fiscal year of baseline database",
    )
    co2_metric_type: str | None = Field(
        default="Weighted Average Emission Rate (excluding renewable energy sources / RES)",
        description="Type of grid emission factor",
    )
    co2_includes_renewables: bool | None = Field(
        default=False,
        description="Whether the baseline calculation incorporates grid-connected renewable energy generation",
    )
    co2_official_url: str | None = Field(
        default="https://cea.nic.in/wp-content/uploads/baseline/2024/01/User_Guide__Version_19.0.pdf",
        description="Official CEA User Guide and baseline documentation URL",
    )


class DeviceEnergyAnalytics(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: str
    pc_number: str
    device_name: str
    lab_id: str | None
    lab_name: str
    shutdown_commands_dispatched_count: int = Field(default=0, ge=0, description="Successfully dispatched shutdown commands (OS accepted)")
    shutdown_events_count: int = Field(default=0, ge=0, description="Alias for shutdown_commands_dispatched_count for backward compatibility")
    simulated_events_count: int = Field(default=0, ge=0, description="Simulated/mock demonstration events (strictly excluded from savings)")
    incomplete_or_failed_events_count: int = Field(default=0, ge=0, description="Failed or incomplete shutdown attempts (excluded from savings)")
    saved_hours: float = Field(default=0.0, ge=0.0, description="Estimated potential hours in off-state")
    potential_energy_avoided_kwh: float = Field(default=0.0, ge=0.0, description="Estimated electricity potentially avoided in kWh")
    energy_saved_kwh: float = Field(default=0.0, ge=0.0, description="Alias for potential_energy_avoided_kwh for backward compatibility")
    potential_cost_avoided: float | None = Field(default=None, description="Estimated cost potentially avoided (None if tariff unconfigured)")
    cost_saved: float | None = Field(default=None, description="Alias for potential_cost_avoided for backward compatibility")
    co2_avoided_kg: float | None = Field(default=None, description="Estimated CO2 avoided in kg based on CEA baseline")
    measurement_type: str = "ESTIMATED"
    energy_metric_type: str = "ESTIMATED_POTENTIAL_AVOIDED"
    physically_verified_power_off: bool = False
    is_energy_measured: bool = False
    energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)


class LabEnergyAnalytics(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    lab_id: str
    lab_name: str
    total_devices: int = Field(default=0, ge=0)
    shutdown_commands_dispatched_count: int = Field(default=0, ge=0)
    shutdown_events_count: int = Field(default=0, ge=0)
    simulated_events_count: int = Field(default=0, ge=0)
    incomplete_or_failed_events_count: int = Field(default=0, ge=0)
    saved_hours: float = Field(default=0.0, ge=0.0)
    potential_energy_avoided_kwh: float = Field(default=0.0, ge=0.0)
    energy_saved_kwh: float = Field(default=0.0, ge=0.0)
    potential_cost_avoided: float | None = None
    cost_saved: float | None = None
    co2_avoided_kg: float | None = None
    workstations: list[DeviceEnergyAnalytics] = Field(default_factory=list)
    energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)


class EnergyAnalyticsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reporting_period: str
    start_time: datetime | None
    end_time: datetime | None
    is_estimated: bool = True
    measurement_type: str = "ESTIMATED"
    energy_metric_type: str = "ESTIMATED_POTENTIAL_AVOIDED"
    physically_verified_power_off: bool = False
    is_energy_measured: bool = False
    verification_status: str = "COMMAND_DISPATCHED_ESTIMATE"
    verification_note: str = (
        "Energy avoidance figures are mathematical model estimates associated with successfully dispatched "
        "operating system shutdown commands. Physical power-off and actual electricity consumption have not been "
        "measured because workstations lack independent hardware meters, current sensors, or smart PDUs."
    )
    calculation_method: str = (
        "Sum of merged non-overlapping off-duration intervals following confirmed operating system shutdown commands "
        "multiplied by (idle_wattage - standby_wattage) / 1000. Simulated, failed, cancelled, and incomplete attempts "
        "as well as telemetry silence are strictly excluded."
    )
    assumptions: EnergyAssumptions
    total_labs: int = Field(default=0, ge=0)
    total_workstations: int = Field(default=0, ge=0)
    total_shutdown_commands_dispatched: int = Field(default=0, ge=0)
    total_shutdown_events: int = Field(default=0, ge=0, description="Alias for total_shutdown_commands_dispatched")
    simulated_events_count: int = Field(default=0, ge=0)
    incomplete_or_failed_events_count: int = Field(default=0, ge=0)
    total_saved_hours: float = Field(default=0.0, ge=0.0)
    total_potential_energy_avoided_kwh: float = Field(default=0.0, ge=0.0)
    total_energy_saved_kwh: float = Field(default=0.0, ge=0.0, description="Alias for total_potential_energy_avoided_kwh")
    total_potential_cost_avoided: float | None = None
    total_cost_saved: float | None = Field(default=None, description="Alias for total_potential_cost_avoided")
    co2_avoided_kg: float | None = None
    labs: list[LabEnergyAnalytics] = Field(default_factory=list)
    total_energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    estimated_cost: float | None = None
    active_devices: int = Field(default=0, ge=0)
    average_consumption_kwh_per_device: float = Field(default=0.0, ge=0.0)
    idle_energy_consumed_kwh: float = Field(default=0.0, ge=0.0)
    active_duration_seconds: float = Field(default=0.0, ge=0.0)
    idle_duration_seconds: float = Field(default=0.0, ge=0.0)
    background_work_duration_seconds: float = Field(default=0.0, ge=0.0)
    granularity: str = "daily"
    series: list[EnergySeriesPoint] = Field(default_factory=list)
    devices: list[DeviceEnergyDurationAnalytics] = Field(default_factory=list)


# Export Phase E2 energy estimation schemas
from .energy_estimation import (
    EnergyConsumptionEstimate,
    EnergyEstimationRequest,
    EnergyEstimationResponse,
    PotentialSavingsEstimate,
)

__all__ = [
    "EnergySeriesPoint",
    "DeviceEnergyDurationAnalytics",
    "EnergyAssumptions",
    "DeviceEnergyAnalytics",
    "LabEnergyAnalytics",
    "EnergyAnalyticsResponse",
    "EnergyConsumptionEstimate",
    "PotentialSavingsEstimate",
    "EnergyEstimationRequest",
    "EnergyEstimationResponse",
]

