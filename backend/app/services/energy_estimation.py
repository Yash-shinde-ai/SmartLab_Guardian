"""
Standalone Energy Estimation Service (Phase E1)

Provides transparent, deterministic energy and cost estimation formulas,
configurable power profiles, electricity tariff configuration, and strict
data-quality safeguards for SmartLab Guardian.

Physical and Financial Formulas:
1. Energy Calculation:
   energy_kwh = average_power_watts * duration_seconds / 3_600_000

2. Cost Calculation:
   estimated_cost = energy_kwh * tariff_per_kwh

3. Potential Savings Calculation:
   potential_savings_kwh = max(0.0, current_estimated_power_watts - target_estimated_power_watts)
                          * eligible_duration_seconds / 3_600_000

4. Potential Cost Savings:
   potential_cost_savings = potential_savings_kwh * tariff_per_kwh

Data Quality & Integrity Safeguards:
- Strict typing and explicit units across all inputs and outputs.
- Distinguishes ESTIMATED from MEASURED energy and records the power method used.
- Validates and rejects negative durations, negative power, negative tariffs, and non-finite values (NaN, Inf).
- Zero-duration intervals and zero-power intervals return clean zero values.
- Rejects missing or stale telemetry with explicit errors; never silently fabricates zero energy.
- Keeps actual calculated energy consumption strictly separated from hypothetical avoided savings.
- Illustrative power profiles are explicitly designated as uncalibrated engineering assumptions.
"""

from dataclasses import dataclass, field
from enum import Enum
import math
import os
from typing import Any, Optional


class MeasurementType(str, Enum):
    """Distinguishes whether an energy value is based on physical measurement or model estimation."""
    ESTIMATED = "ESTIMATED"
    MEASURED = "MEASURED"


class PowerMethod(str, Enum):
    """Identifies the specific provenance and method used to determine power draw."""
    PROFILE_ACTIVE = "PROFILE_ACTIVE"
    PROFILE_IDLE = "PROFILE_IDLE"
    PROFILE_SLEEP = "PROFILE_SLEEP"
    PROFILE_OFF = "PROFILE_OFF"
    PROFILE_CUSTOM = "PROFILE_CUSTOM"
    TELEMETRY_LOAD_MODEL = "TELEMETRY_LOAD_MODEL"
    HARDWARE_MEASURED = "HARDWARE_MEASURED"


class EnergyDataQualityError(ValueError):
    """Raised when an energy calculation input violates physical constraints or data quality standards."""
    pass


MAX_TARIFF_PER_KWH = 10_000.0


def _validate_finite_non_negative(value: float, name: str) -> float:
    """Validate that a numeric parameter is finite and non-negative."""
    if not isinstance(value, (int, float)):
        raise EnergyDataQualityError(f"'{name}' must be a numeric value, got {type(value).__name__}")
    if not math.isfinite(value):
        raise EnergyDataQualityError(f"'{name}' must be a finite numeric value, got {value}")
    if value < 0.0:
        raise EnergyDataQualityError(f"'{name}' cannot be negative, got {value}")
    return float(value)


@dataclass(frozen=True)
class PowerProfile:
    """
    Configurable power profile representing expected wattage in different operating states.

    NOTE ON CALIBRATION:
    Unless is_calibrated=True, all wattage values are illustrative assumptions based on
    typical hardware specifications, NOT verified measurements of a specific physical device.
    """
    profile_name: str = "Standard Workstation (Illustrative Default)"
    active_watts: float = 120.0
    idle_watts: float = 65.0
    sleep_watts: float = 2.0
    off_watts: float = 1.0
    is_calibrated: bool = False
    description: str = (
        "Illustrative default power profile based on typical desktop workstations. "
        "These values represent assumptions and are not calibrated to specific hardware."
    )

    def __post_init__(self) -> None:
        _validate_finite_non_negative(self.active_watts, "active_watts")
        _validate_finite_non_negative(self.idle_watts, "idle_watts")
        _validate_finite_non_negative(self.sleep_watts, "sleep_watts")
        _validate_finite_non_negative(self.off_watts, "off_watts")


@dataclass(frozen=True)
class TariffConfig:
    """Electricity tariff rate per kilowatt-hour (kWh)."""
    rate_per_kwh: float
    currency: str = "INR"
    label: str = "Standard Institutional Electricity Tariff"

    def __post_init__(self) -> None:
        rate = _validate_finite_non_negative(self.rate_per_kwh, "rate_per_kwh")
        if rate > MAX_TARIFF_PER_KWH:
            raise EnergyDataQualityError(
                f"'rate_per_kwh' cannot exceed {MAX_TARIFF_PER_KWH:g}"
            )
        currency = self.currency.strip().upper() if self.currency else ""
        if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
            raise EnergyDataQualityError("Tariff currency must be a three-letter ISO currency code")
        object.__setattr__(self, "rate_per_kwh", rate)
        object.__setattr__(self, "currency", currency)


@dataclass(frozen=True)
class EnergyCalculationResult:
    """
    Result of calculating actual or estimated energy consumption over a duration.
    All units are explicit.
    """
    duration_seconds: float
    power_watts: float
    energy_kwh: float
    cost: Optional[float]
    currency: Optional[str]
    measurement_type: MeasurementType
    power_method: PowerMethod
    is_calibrated: bool
    data_quality_flags: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PotentialSavingsResult:
    """
    Result of calculating hypothetical avoided energy waste.
    Strictly separated from actual consumption metrics.
    All units are explicit.
    """
    eligible_duration_seconds: float
    current_power_watts: float
    target_power_watts: float
    delta_power_watts: float
    potential_savings_kwh: float
    potential_cost_savings: Optional[float]
    currency: Optional[str]
    current_method: PowerMethod
    target_method: PowerMethod
    is_calibrated: bool
    assumptions_note: str = ""


class EnergyEstimationService:
    """
    Core energy estimation and calculation engine for SmartLab Guardian.
    Independent, deterministic, and free of database/network dependencies.
    """

    JOULES_PER_KWH: float = 3_600_000.0  # 1000 W * 3600 seconds

    @classmethod
    def calculate_energy(
        cls,
        power_watts: float,
        duration_seconds: float,
        tariff: Optional[TariffConfig] = None,
        measurement_type: MeasurementType = MeasurementType.ESTIMATED,
        power_method: PowerMethod = PowerMethod.PROFILE_ACTIVE,
        is_calibrated: bool = False,
    ) -> EnergyCalculationResult:
        """
        Calculate energy consumption in kWh and monetary cost:
        energy_kwh = average_power_watts * duration_seconds / 3_600_000
        cost = energy_kwh * tariff_per_kwh
        """
        valid_power = _validate_finite_non_negative(power_watts, "power_watts")
        valid_duration = _validate_finite_non_negative(duration_seconds, "duration_seconds")

        # Zero-duration or zero-power produces clean zero
        if valid_duration == 0.0 or valid_power == 0.0:
            energy_kwh = 0.0
        else:
            energy_kwh = (valid_power * valid_duration) / cls.JOULES_PER_KWH

        cost: Optional[float] = None
        currency: Optional[str] = None
        if tariff is not None:
            cost = energy_kwh * tariff.rate_per_kwh
            currency = tariff.currency

        return EnergyCalculationResult(
            duration_seconds=valid_duration,
            power_watts=valid_power,
            energy_kwh=energy_kwh,
            cost=cost,
            currency=currency,
            measurement_type=measurement_type,
            power_method=power_method,
            is_calibrated=is_calibrated,
        )

    @classmethod
    def calculate_potential_savings(
        cls,
        current_estimated_power_watts: float,
        target_estimated_power_watts: float,
        eligible_duration_seconds: float,
        tariff: Optional[TariffConfig] = None,
        current_method: PowerMethod = PowerMethod.PROFILE_IDLE,
        target_method: PowerMethod = PowerMethod.PROFILE_SLEEP,
        is_calibrated: bool = False,
        assumptions_note: str = "",
    ) -> PotentialSavingsResult:
        """
        Calculate hypothetical avoided energy waste in kWh and monetary savings:
        potential_savings_kwh = max(0, current_watts - target_watts) * eligible_duration_seconds / 3_600_000
        potential_cost_savings = potential_savings_kwh * tariff_per_kwh
        """
        valid_current = _validate_finite_non_negative(current_estimated_power_watts, "current_estimated_power_watts")
        valid_target = _validate_finite_non_negative(target_estimated_power_watts, "target_estimated_power_watts")
        valid_duration = _validate_finite_non_negative(eligible_duration_seconds, "eligible_duration_seconds")

        delta_watts = max(0.0, valid_current - valid_target)

        if valid_duration == 0.0 or delta_watts == 0.0:
            potential_savings_kwh = 0.0
        else:
            potential_savings_kwh = (delta_watts * valid_duration) / cls.JOULES_PER_KWH

        potential_cost: Optional[float] = None
        currency: Optional[str] = None
        if tariff is not None:
            potential_cost = potential_savings_kwh * tariff.rate_per_kwh
            currency = tariff.currency

        return PotentialSavingsResult(
            eligible_duration_seconds=valid_duration,
            current_power_watts=valid_current,
            target_power_watts=valid_target,
            delta_power_watts=delta_watts,
            potential_savings_kwh=potential_savings_kwh,
            potential_cost_savings=potential_cost,
            currency=currency,
            current_method=current_method,
            target_method=target_method,
            is_calibrated=is_calibrated,
            assumptions_note=assumptions_note,
        )

    @classmethod
    def estimate_state_energy(
        cls,
        state: str,
        duration_seconds: float,
        profile: Optional[PowerProfile] = None,
        tariff: Optional[TariffConfig] = None,
        measured_watts: Optional[float] = None,
    ) -> EnergyCalculationResult:
        """
        Estimate energy consumed while in a specific workstation state.
        Caller-supplied wattage is an unverified estimate, not measurement evidence.
        """
        _validate_finite_non_negative(duration_seconds, "duration_seconds")

        if measured_watts is not None:
            valid_custom = _validate_finite_non_negative(measured_watts, "measured_watts")
            return cls.calculate_energy(
                power_watts=valid_custom,
                duration_seconds=duration_seconds,
                tariff=tariff,
                measurement_type=MeasurementType.ESTIMATED,
                power_method=PowerMethod.PROFILE_CUSTOM,
                is_calibrated=False,
            )

        resolved_profile = profile if profile is not None else cls.get_default_power_profile()
        normalized_state = state.strip().upper() if state else "UNKNOWN"

        if normalized_state in {"ACTIVE", "BACKGROUND_WORK"}:
            watts = resolved_profile.active_watts
            method = PowerMethod.PROFILE_ACTIVE
        elif normalized_state in {"IDLE", "LIKELY_UNUSED"}:
            watts = resolved_profile.idle_watts
            method = PowerMethod.PROFILE_IDLE
        elif normalized_state in {"SLEEP", "STANDBY", "WARNING", "SHUTDOWN_PENDING"}:
            watts = resolved_profile.sleep_watts
            method = PowerMethod.PROFILE_SLEEP
        elif normalized_state in {"OFF", "SHUTDOWN", "POWER_OFF", "OFFLINE"}:
            # Offline workstations with power off draw standby/off power
            watts = resolved_profile.off_watts
            method = PowerMethod.PROFILE_OFF
        else:
            raise EnergyDataQualityError(
                f"Unknown workstation state '{state}': cannot estimate power without a recognized state or measured wattage."
            )

        return cls.calculate_energy(
            power_watts=watts,
            duration_seconds=duration_seconds,
            tariff=tariff,
            measurement_type=MeasurementType.ESTIMATED,
            power_method=method,
            is_calibrated=resolved_profile.is_calibrated,
        )

    @classmethod
    def estimate_from_telemetry(
        cls,
        telemetry: Any,
        duration_seconds: float,
        profile: Optional[PowerProfile] = None,
        tariff: Optional[TariffConfig] = None,
        is_stale: bool = False,
    ) -> EnergyCalculationResult:
        """
        Estimate power consumption using telemetry load modeling.

        Data Quality Requirements:
        - Missing telemetry raises EnergyDataQualityError (does NOT invent data).
        - Stale telemetry raises EnergyDataQualityError (does NOT silently treat as zero).
        - Non-finite CPU metrics raise EnergyDataQualityError.
        """
        if telemetry is None:
            raise EnergyDataQualityError(
                "Missing telemetry: cannot estimate power or energy consumption when telemetry is unavailable."
            )

        # Check explicit parameter or object attribute
        if is_stale or getattr(telemetry, "is_stale", False):
            raise EnergyDataQualityError(
                "Stale telemetry: cannot estimate energy consumption using unverified or stale telemetry."
            )

        cpu_percent = getattr(telemetry, "cpu_percent", None)
        if cpu_percent is None:
            raise EnergyDataQualityError("Telemetry missing 'cpu_percent' metric.")

        valid_cpu = _validate_finite_non_negative(float(cpu_percent), "cpu_percent")
        if valid_cpu > 100.0:
            raise EnergyDataQualityError(f"cpu_percent exceeds 100.0%: got {valid_cpu}")

        resolved_profile = profile if profile is not None else cls.get_default_power_profile()

        # Dynamic linear interpolation between idle power and active power based on CPU utilization
        # power = idle_watts + (active_watts - idle_watts) * (cpu_percent / 100)
        power_range = max(0.0, resolved_profile.active_watts - resolved_profile.idle_watts)
        estimated_watts = resolved_profile.idle_watts + (power_range * (valid_cpu / 100.0))

        return cls.calculate_energy(
            power_watts=estimated_watts,
            duration_seconds=duration_seconds,
            tariff=tariff,
            measurement_type=MeasurementType.ESTIMATED,
            power_method=PowerMethod.TELEMETRY_LOAD_MODEL,
            is_calibrated=resolved_profile.is_calibrated,
        )

    @classmethod
    def get_default_power_profile(cls) -> PowerProfile:
        """
        Load standard power profile from environment variables or illustrative defaults.
        Clearly records that uncalibrated defaults are assumptions.
        """
        try:
            active = float(os.getenv("SMARTLAB_POWER_ACTIVE_WATTS", "120.0"))
            idle = float(os.getenv("SMARTLAB_POWER_IDLE_WATTS", "65.0"))
            sleep = float(os.getenv("SMARTLAB_POWER_SLEEP_WATTS", "2.0"))
            off = float(os.getenv("SMARTLAB_POWER_OFF_WATTS", "1.0"))
        except ValueError as exc:
            raise EnergyDataQualityError("Power-profile wattage settings must be numeric") from exc
        calibrated = os.getenv("SMARTLAB_POWER_IS_CALIBRATED", "false").lower() in {"1", "true", "yes"}
        name = os.getenv("SMARTLAB_POWER_PROFILE_NAME", "Standard Workstation (Illustrative Default)")

        return PowerProfile(
            profile_name=name,
            active_watts=active,
            idle_watts=idle,
            sleep_watts=sleep,
            off_watts=off,
            is_calibrated=calibrated,
            description="Configured from environment. Defaults represent illustrative engineering assumptions."
        )

    @classmethod
    def get_default_tariff(cls) -> Optional[TariffConfig]:
        """
        Load default electricity tariff from environment if configured.
        Returns None if SMARTLAB_TARIFF_PER_KWH is unconfigured.
        """
        raw_rate = os.getenv("SMARTLAB_TARIFF_PER_KWH")
        if not raw_rate or not raw_rate.strip():
            return None

        try:
            rate = float(raw_rate)
        except ValueError as exc:
            raise EnergyDataQualityError(
                "SMARTLAB_TARIFF_PER_KWH must be a finite non-negative number"
            ) from exc
        currency = os.getenv("SMARTLAB_TARIFF_CURRENCY", "INR")
        return TariffConfig(rate_per_kwh=rate, currency=currency)

    @classmethod
    def resolve_tariff(
        cls,
        rate_override: Optional[float] = None,
        currency_override: Optional[str] = None,
    ) -> Optional[TariffConfig]:
        """Resolve request values before the shared environment tariff; never invent a rate."""
        if rate_override is None:
            configured = cls.get_default_tariff()
            if configured is None:
                if currency_override is not None:
                    TariffConfig(0.0, currency_override)
                return None
            if currency_override is None:
                return configured
            return TariffConfig(configured.rate_per_kwh, currency_override)

        currency = currency_override or os.getenv("SMARTLAB_TARIFF_CURRENCY", "INR")
        return TariffConfig(rate_per_kwh=rate_override, currency=currency)
