"""
Unit Test Suite for Standalone Energy Estimation Service (Phase E1)

Covers all Phase E1 requirements:
1. Correct energy calculations.
2. Correct cost calculations.
3. Correct potential savings calculations.
4. Zero-duration intervals.
5. Zero power.
6. Negative values (power, duration, tariff).
7. NaN and infinity rejection.
8. Missing or stale telemetry handling (no silent zeroing).
9. Strict separation of actual consumption from hypothetical savings.
10. Measured power inputs labeled as MEASURED, not ESTIMATED.
11. Illustrative assumptions clearly identified.
12. Rounding and floating-point precision.
"""

from dataclasses import dataclass
import math
import pytest

from backend.app.services.energy_estimation import (
    EnergyCalculationResult,
    EnergyDataQualityError,
    EnergyEstimationService,
    MeasurementType,
    PotentialSavingsResult,
    PowerMethod,
    PowerProfile,
    TariffConfig,
)


@dataclass
class DummyTelemetry:
    cpu_percent: float = 25.0
    memory_percent: float = 50.0
    is_stale: bool = False


# -----------------------------------------------------------------------------
# 1. Correct Energy Calculations
# -----------------------------------------------------------------------------
def test_energy_calculation_known_values():
    """Validates: energy_kwh = average_power_watts * duration_seconds / 3_600_000."""
    # 1000 W for 3600 seconds = exactly 1.0 kWh
    res1 = EnergyEstimationService.calculate_energy(power_watts=1000.0, duration_seconds=3600.0)
    assert res1.energy_kwh == pytest.approx(1.0, rel=1e-9)
    assert res1.power_watts == 1000.0
    assert res1.duration_seconds == 3600.0
    assert res1.cost is None  # No tariff provided

    # 65 W (typical idle) for 3600 seconds = 0.065 kWh
    res2 = EnergyEstimationService.calculate_energy(power_watts=65.0, duration_seconds=3600.0)
    assert res2.energy_kwh == pytest.approx(0.065, rel=1e-9)

    # 120 W (active load) for 1800 seconds (30 mins) = 0.060 kWh
    res3 = EnergyEstimationService.calculate_energy(power_watts=120.0, duration_seconds=1800.0)
    assert res3.energy_kwh == pytest.approx(0.060, rel=1e-9)


# -----------------------------------------------------------------------------
# 2. Correct Cost Calculations
# -----------------------------------------------------------------------------
def test_cost_calculation():
    """Validates: estimated_cost = energy_kwh * tariff_per_kwh."""
    tariff = TariffConfig(rate_per_kwh=8.50, currency="INR")

    # 1.0 kWh at 8.50 INR/kWh = 8.50 INR
    res1 = EnergyEstimationService.calculate_energy(
        power_watts=1000.0,
        duration_seconds=3600.0,
        tariff=tariff,
    )
    assert res1.energy_kwh == pytest.approx(1.0, rel=1e-9)
    assert res1.cost == pytest.approx(8.50, rel=1e-9)
    assert res1.currency == "INR"

    # 0.065 kWh at 8.50 INR/kWh = 0.5525 INR
    res2 = EnergyEstimationService.calculate_energy(
        power_watts=65.0,
        duration_seconds=3600.0,
        tariff=tariff,
    )
    assert res2.cost == pytest.approx(0.065 * 8.50, rel=1e-9)


# -----------------------------------------------------------------------------
# 3. Correct Potential Savings Calculations
# -----------------------------------------------------------------------------
def test_potential_savings_calculation():
    """
    Validates:
    potential_savings_kwh = max(0, current_watts - target_watts) * eligible_duration_seconds / 3_600_000
    potential_cost_savings = potential_savings_kwh * tariff_per_kwh
    """
    tariff = TariffConfig(rate_per_kwh=10.0, currency="INR")

    # Current: 65 W (idle), Target: 2 W (sleep) -> Delta: 63 W for 1 hour (3600s)
    # Savings: 63 * 3600 / 3,600,000 = 0.063 kWh
    # Cost savings: 0.063 * 10 = 0.63 INR
    savings = EnergyEstimationService.calculate_potential_savings(
        current_estimated_power_watts=65.0,
        target_estimated_power_watts=2.0,
        eligible_duration_seconds=3600.0,
        tariff=tariff,
    )
    assert savings.current_power_watts == 65.0
    assert savings.target_power_watts == 2.0
    assert savings.delta_power_watts == 63.0
    assert savings.potential_savings_kwh == pytest.approx(0.063, rel=1e-9)
    assert savings.potential_cost_savings == pytest.approx(0.63, rel=1e-9)
    assert savings.currency == "INR"


def test_potential_savings_never_negative():
    """When target wattage exceeds current wattage, savings must clamp cleanly to 0."""
    savings = EnergyEstimationService.calculate_potential_savings(
        current_estimated_power_watts=50.0,
        target_estimated_power_watts=120.0,  # Target draws more than current
        eligible_duration_seconds=3600.0,
    )
    assert savings.delta_power_watts == 0.0
    assert savings.potential_savings_kwh == 0.0
    assert savings.potential_cost_savings is None


# -----------------------------------------------------------------------------
# 4. Zero-Duration Intervals
# -----------------------------------------------------------------------------
def test_zero_duration_intervals():
    """Validates that a 0-second duration produces 0.0 kWh cleanly."""
    tariff = TariffConfig(rate_per_kwh=9.0, currency="INR")

    res = EnergyEstimationService.calculate_energy(
        power_watts=120.0,
        duration_seconds=0.0,
        tariff=tariff,
    )
    assert res.energy_kwh == 0.0
    assert res.cost == 0.0
    assert res.duration_seconds == 0.0

    savings = EnergyEstimationService.calculate_potential_savings(
        current_estimated_power_watts=120.0,
        target_estimated_power_watts=2.0,
        eligible_duration_seconds=0.0,
        tariff=tariff,
    )
    assert savings.potential_savings_kwh == 0.0
    assert savings.potential_cost_savings == 0.0


# -----------------------------------------------------------------------------
# 5. Zero Power
# -----------------------------------------------------------------------------
def test_zero_power():
    """Validates that 0 W over any duration produces 0.0 kWh cleanly."""
    tariff = TariffConfig(rate_per_kwh=8.0, currency="INR")

    res = EnergyEstimationService.calculate_energy(
        power_watts=0.0,
        duration_seconds=7200.0,
        tariff=tariff,
    )
    assert res.energy_kwh == 0.0
    assert res.cost == 0.0
    assert res.power_watts == 0.0


# -----------------------------------------------------------------------------
# 6. Negative Values Rejected
# -----------------------------------------------------------------------------
def test_negative_values_rejected():
    """Validates that negative power, duration, or tariff rate raise EnergyDataQualityError."""
    # Negative power
    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        EnergyEstimationService.calculate_energy(power_watts=-10.0, duration_seconds=3600.0)

    # Negative duration
    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        EnergyEstimationService.calculate_energy(power_watts=100.0, duration_seconds=-5.0)

    # Negative tariff in TariffConfig
    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        TariffConfig(rate_per_kwh=-1.5)

    # Negative values in PowerProfile
    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        PowerProfile(active_watts=-50.0)

    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        PowerProfile(idle_watts=-10.0)

    # Negative savings duration or wattage
    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        EnergyEstimationService.calculate_potential_savings(
            current_estimated_power_watts=-5.0,
            target_estimated_power_watts=2.0,
            eligible_duration_seconds=100.0,
        )

    with pytest.raises(EnergyDataQualityError, match="cannot be negative"):
        EnergyEstimationService.calculate_potential_savings(
            current_estimated_power_watts=65.0,
            target_estimated_power_watts=-2.0,
            eligible_duration_seconds=100.0,
        )


# -----------------------------------------------------------------------------
# 7. NaN and Infinity Rejected
# -----------------------------------------------------------------------------
def test_nan_and_infinity_rejected():
    """Validates that non-finite numbers (NaN, Inf, -Inf) are rejected."""
    for invalid_val in [float("nan"), float("inf"), float("-inf")]:
        # Power
        with pytest.raises(EnergyDataQualityError, match="must be a finite numeric value"):
            EnergyEstimationService.calculate_energy(power_watts=invalid_val, duration_seconds=100.0)

        # Duration
        with pytest.raises(EnergyDataQualityError, match="must be a finite numeric value"):
            EnergyEstimationService.calculate_energy(power_watts=50.0, duration_seconds=invalid_val)

        # Tariff rate
        with pytest.raises(EnergyDataQualityError, match="must be a finite numeric value"):
            TariffConfig(rate_per_kwh=invalid_val)

        # PowerProfile wattage
        with pytest.raises(EnergyDataQualityError, match="must be a finite numeric value"):
            PowerProfile(active_watts=invalid_val)

        # Savings inputs
        with pytest.raises(EnergyDataQualityError, match="must be a finite numeric value"):
            EnergyEstimationService.calculate_potential_savings(
                current_estimated_power_watts=invalid_val,
                target_estimated_power_watts=2.0,
                eligible_duration_seconds=100.0,
            )


# -----------------------------------------------------------------------------
# 8. Missing and Stale Telemetry Handling
# -----------------------------------------------------------------------------
def test_missing_telemetry_raises_error_not_zero():
    """Missing telemetry must raise an explicit error rather than inventing zero measurements."""
    with pytest.raises(EnergyDataQualityError, match="Missing telemetry"):
        EnergyEstimationService.estimate_from_telemetry(
            telemetry=None,
            duration_seconds=3600.0,
        )


def test_stale_telemetry_raises_error_not_zero():
    """Stale telemetry must raise an explicit error rather than silently assuming zero or live energy."""
    # 1. Passing is_stale=True flag
    fresh_telemetry = DummyTelemetry(cpu_percent=30.0, is_stale=False)
    with pytest.raises(EnergyDataQualityError, match="Stale telemetry"):
        EnergyEstimationService.estimate_from_telemetry(
            telemetry=fresh_telemetry,
            duration_seconds=3600.0,
            is_stale=True,
        )

    # 2. Telemetry object marked with is_stale=True
    stale_telemetry = DummyTelemetry(cpu_percent=40.0, is_stale=True)
    with pytest.raises(EnergyDataQualityError, match="Stale telemetry"):
        EnergyEstimationService.estimate_from_telemetry(
            telemetry=stale_telemetry,
            duration_seconds=3600.0,
        )


def test_telemetry_missing_cpu_raises_error():
    """Telemetry without a cpu_percent metric cannot be modeled."""
    bad_telemetry = object()
    with pytest.raises(EnergyDataQualityError, match="missing 'cpu_percent'"):
        EnergyEstimationService.estimate_from_telemetry(
            telemetry=bad_telemetry,
            duration_seconds=60.0,
        )


# -----------------------------------------------------------------------------
# 9. Separation of Actual Consumption and Hypothetical Savings
# -----------------------------------------------------------------------------
def test_separation_of_consumption_and_hypothetical_savings():
    """Validates that actual energy and hypothetical avoided savings have separate types and fields."""
    calc_result = EnergyEstimationService.calculate_energy(power_watts=65.0, duration_seconds=3600.0)
    savings_result = EnergyEstimationService.calculate_potential_savings(
        current_estimated_power_watts=65.0,
        target_estimated_power_watts=2.0,
        eligible_duration_seconds=3600.0,
    )

    # Type separation
    assert isinstance(calc_result, EnergyCalculationResult)
    assert isinstance(savings_result, PotentialSavingsResult)

    # Field separation
    assert hasattr(calc_result, "energy_kwh")
    assert not hasattr(calc_result, "potential_savings_kwh")

    assert hasattr(savings_result, "potential_savings_kwh")
    assert not hasattr(savings_result, "energy_kwh")


# -----------------------------------------------------------------------------
# 10. Measured Power Inputs Labeled as MEASURED, not ESTIMATED
# -----------------------------------------------------------------------------
def test_measured_power_input_labeled_as_measured():
    """When a measured power reading is supplied, result must be tagged MEASURED with HARDWARE_MEASURED method."""
    result_measured = EnergyEstimationService.estimate_state_energy(
        state="ACTIVE",
        duration_seconds=3600.0,
        measured_watts=115.4,
    )
    assert result_measured.measurement_type == MeasurementType.MEASURED
    assert result_measured.power_method == PowerMethod.HARDWARE_MEASURED
    assert result_measured.is_calibrated is True
    assert result_measured.power_watts == 115.4

    # Default estimation without measured_watts must remain ESTIMATED
    result_estimated = EnergyEstimationService.estimate_state_energy(
        state="ACTIVE",
        duration_seconds=3600.0,
        measured_watts=None,
    )
    assert result_estimated.measurement_type == MeasurementType.ESTIMATED
    assert result_estimated.power_method == PowerMethod.PROFILE_ACTIVE
    assert result_estimated.is_calibrated is False


# -----------------------------------------------------------------------------
# 11. State Energy Mapping and Rejection of Unknown States
# -----------------------------------------------------------------------------
def test_state_energy_mapping():
    """Validates mapping from workstation intelligence states to power profiles."""
    profile = PowerProfile(active_watts=100.0, idle_watts=50.0, sleep_watts=3.0, off_watts=1.0)

    # ACTIVE
    act = EnergyEstimationService.estimate_state_energy("ACTIVE", 3600.0, profile=profile)
    assert act.power_watts == 100.0
    assert act.power_method == PowerMethod.PROFILE_ACTIVE

    # IDLE
    idl = EnergyEstimationService.estimate_state_energy("IDLE", 3600.0, profile=profile)
    assert idl.power_watts == 50.0
    assert idl.power_method == PowerMethod.PROFILE_IDLE

    # SLEEP / STANDBY
    slp = EnergyEstimationService.estimate_state_energy("SLEEP", 3600.0, profile=profile)
    assert slp.power_watts == 3.0
    assert slp.power_method == PowerMethod.PROFILE_SLEEP

    # OFF / OFFLINE
    off = EnergyEstimationService.estimate_state_energy("OFFLINE", 3600.0, profile=profile)
    assert off.power_watts == 1.0
    assert off.power_method == PowerMethod.PROFILE_OFF

    # Unknown state without measured power must be rejected
    with pytest.raises(EnergyDataQualityError, match="Unknown workstation state"):
        EnergyEstimationService.estimate_state_energy("NON_EXISTENT_STATE", 3600.0, profile=profile)


# -----------------------------------------------------------------------------
# 12. Telemetry Dynamic Load Modeling
# -----------------------------------------------------------------------------
def test_telemetry_load_modeling():
    """Validates load-interpolated power between idle and active wattage based on CPU utilization."""
    profile = PowerProfile(active_watts=120.0, idle_watts=60.0)

    # At 0% CPU -> idle power (60.0 W)
    t0 = DummyTelemetry(cpu_percent=0.0)
    res0 = EnergyEstimationService.estimate_from_telemetry(t0, duration_seconds=3600.0, profile=profile)
    assert res0.power_watts == 60.0
    assert res0.energy_kwh == pytest.approx(0.060, rel=1e-9)

    # At 100% CPU -> active power (120.0 W)
    t100 = DummyTelemetry(cpu_percent=100.0)
    res100 = EnergyEstimationService.estimate_from_telemetry(t100, duration_seconds=3600.0, profile=profile)
    assert res100.power_watts == 120.0
    assert res100.energy_kwh == pytest.approx(0.120, rel=1e-9)

    # At 50% CPU -> midpoint: 60 + (120 - 60) * 0.5 = 90.0 W
    t50 = DummyTelemetry(cpu_percent=50.0)
    res50 = EnergyEstimationService.estimate_from_telemetry(t50, duration_seconds=3600.0, profile=profile)
    assert res50.power_watts == 90.0
    assert res50.energy_kwh == pytest.approx(0.090, rel=1e-9)


# -----------------------------------------------------------------------------
# 13. Illustrative Assumptions Explicitly Documented
# -----------------------------------------------------------------------------
def test_illustrative_assumptions_labeled():
    """Validates that default profiles are explicitly marked as illustrative and uncalibrated."""
    default_profile = PowerProfile()
    assert default_profile.is_calibrated is False
    assert "illustrative default" in default_profile.profile_name.lower()
    assert "not calibrated" in default_profile.description.lower()


# -----------------------------------------------------------------------------
# 14. Rounding and Floating-Point Precision
# -----------------------------------------------------------------------------
def test_floating_point_precision_and_subsecond_duration():
    """Validates sub-second durations and high precision without loss or truncation."""
    # 0.5 seconds at 100 W: (100 * 0.5) / 3,600,000 = 50 / 3,600,000 = 1 / 72,000 kWh
    res = EnergyEstimationService.calculate_energy(power_watts=100.0, duration_seconds=0.5)
    expected_kwh = 50.0 / 3_600_000.0
    assert res.energy_kwh == pytest.approx(expected_kwh, rel=1e-12)

    # 24 hours (86,400s) at 65 W: (65 * 86,400) / 3,600,000 = 1.56 kWh
    res_day = EnergyEstimationService.calculate_energy(power_watts=65.0, duration_seconds=86400.0)
    assert res_day.energy_kwh == pytest.approx(1.56, rel=1e-9)
