"""Pydantic schemas for Energy Estimation API (Phase E2).

Provides strictly typed, validated request and response models for
energy calculations, power provenance tracking, tariff application,
and separate hypothetical savings projections.
"""

import math
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class EnergyConsumptionEstimate(BaseModel):
    """Actual or estimated energy consumption over an observation interval."""
    model_config = ConfigDict(from_attributes=True)

    duration_seconds: float = Field(..., ge=0.0, description="Observation or calculation interval in seconds")
    power_watts: float = Field(..., ge=0.0, description="Average power draw in Watts")
    energy_kwh: float = Field(..., ge=0.0, description="Calculated energy consumption in kilowatt-hours (kWh)")
    cost: Optional[float] = Field(default=None, ge=0.0, description="Estimated electricity cost (None if unconfigured)")
    currency: Optional[str] = Field(default=None, description="Tariff currency code (e.g. INR)")
    measurement_type: str = Field(..., description="Classification: 'ESTIMATED' or 'MEASURED'")
    power_method: str = Field(..., description="Specific method used (e.g. PROFILE_ACTIVE, HARDWARE_MEASURED, TELEMETRY_LOAD_MODEL)")
    is_calibrated: bool = Field(default=False, description="Whether power values are calibrated to specific hardware")
    is_energy_measured: bool = Field(default=False, description="True ONLY when hardware-metered power was supplied")


class PotentialSavingsEstimate(BaseModel):
    """Hypothetical avoided energy waste. Strictly separated from actual consumption metrics."""
    model_config = ConfigDict(from_attributes=True)

    eligible_duration_seconds: float = Field(..., ge=0.0, description="Duration of avoidable waste in seconds")
    current_power_watts: float = Field(..., ge=0.0, description="Current power draw in Watts")
    target_power_watts: float = Field(..., ge=0.0, description="Target power draw in Watts")
    delta_power_watts: float = Field(..., ge=0.0, description="Avoidable power draw in Watts (max(0, current - target))")
    potential_savings_kwh: float = Field(..., ge=0.0, description="Hypothetical avoided energy in kilowatt-hours (kWh)")
    potential_cost_savings: Optional[float] = Field(default=None, ge=0.0, description="Hypothetical avoided cost (None if unconfigured)")
    currency: Optional[str] = Field(default=None, description="Tariff currency code")
    current_method: str = Field(..., description="Method used for current power")
    target_method: str = Field(..., description="Method used for target power")
    is_calibrated: bool = Field(default=False, description="Whether power values are calibrated")
    assumptions_note: str = Field(default="", description="Explicit explanation of hypothetical assumptions")


class EnergyEstimationRequest(BaseModel):
    """Request payload for estimating energy consumption and potential savings."""
    model_config = ConfigDict(extra="forbid")

    device_id: Optional[str] = Field(default=None, description="Registered workstation device identifier")
    duration_seconds: float = Field(..., description="Observation interval in seconds (must be non-negative and finite)")
    power_watts: Optional[float] = Field(default=None, description="Average power draw in Watts (must be non-negative and finite)")
    measured_power_watts: Optional[float] = Field(default=None, description="Hardware-metered power draw in Watts")
    state: Optional[str] = Field(default=None, description="Workstation operating state (e.g. ACTIVE, IDLE, SLEEP, OFF)")
    target_power_watts: Optional[float] = Field(default=None, description="Target power in Watts for potential savings calculation")
    target_state: Optional[str] = Field(default=None, description="Target workstation state for potential savings calculation")
    tariff_per_kwh: Optional[float] = Field(default=None, description="Electricity price per kWh")
    currency: Optional[str] = Field(default=None, description="Tariff currency code (defaults to INR)")
    use_telemetry: bool = Field(default=False, description="If true, pull power draw from device's latest valid telemetry")

    @field_validator(
        "duration_seconds",
        "power_watts",
        "measured_power_watts",
        "target_power_watts",
        "tariff_per_kwh",
        mode="after",
    )
    @classmethod
    def validate_finite_non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if not math.isfinite(v):
            raise ValueError("Must be a finite numeric value (NaN and Infinity are not permitted)")
        if v < 0.0:
            raise ValueError("Cannot be negative")
        return v


class EnergyEstimationResponse(BaseModel):
    """Unified response returning consumption, optional potential savings, and provenance metadata."""
    model_config = ConfigDict(from_attributes=True)

    device_id: Optional[str] = Field(default=None, description="Device identifier if associated with a workstation")
    consumption: EnergyConsumptionEstimate = Field(..., description="Actual or estimated energy consumption")
    potential_savings: Optional[PotentialSavingsEstimate] = Field(
        default=None,
        description="Hypothetical avoided energy projection (strictly separated from consumption)",
    )
    is_calibrated: bool = Field(default=False, description="Whether power inputs are calibrated to specific hardware")
    profile_note: str = Field(..., description="Audit statement clarifying assumptions vs physical measurements")
    read_only: bool = Field(
        default=True,
        description="Safety invariant confirming this endpoint is strictly read-only and does not trigger shutdown",
    )
