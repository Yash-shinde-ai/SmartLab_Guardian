from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.database import get_db as _core_get_db
from ..models.models import Device, PCTelemetry
from ..schemas.analytics import EnergyAnalyticsResponse
from ..schemas.energy_estimation import (
    EnergyConsumptionEstimate,
    EnergyEstimationRequest,
    EnergyEstimationResponse,
    PotentialSavingsEstimate,
)
from ..services.energy_analytics import EnergyAnalyticsService
from ..services.energy_estimation import (
    EnergyDataQualityError,
    EnergyEstimationService,
    MeasurementType,
    PowerMethod,
    TariffConfig,
)
from .auth import require_lab_access, require_roles, require_session

router = APIRouter(prefix="/api/v1")


def get_db():
    yield from _core_get_db()


@router.get("/analytics/energy", response_model=EnergyAnalyticsResponse)
def get_energy_analytics(
    time_range: str = Query("today", description="Preset reporting period: today, week, month, all"),
    start_time: datetime | None = Query(None, description="Custom start timestamp (ISO 8601)"),
    end_time: datetime | None = Query(None, description="Custom end timestamp (ISO 8601)"),
    lab_id: str | None = Query(None, description="Filter to a specific laboratory ID"),
    idle_wattage: float = Query(65.0, ge=0.0, description="Estimated workstation idle power in Watts"),
    standby_wattage: float = Query(2.0, ge=0.0, description="Estimated workstation standby power in Watts"),
    tariff_per_kwh: float | None = Query(None, ge=0.0, description="Cost per kWh (None if unconfigured)"),
    currency: str = Query("INR", description="Currency code (e.g. INR, USD, EUR)"),
    co2_factor: float | None = Query(0.82, ge=0.0, description="CO2 emissions factor in kg/kWh (India CEA baseline 0.82)"),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> EnergyAnalyticsResponse:
    """Returns defensible, explainable energy savings estimates across accessible laboratories and workstations."""
    return EnergyAnalyticsService.calculate_energy_savings(
        db=db,
        session=session,
        time_range=time_range,
        start_time=start_time,
        end_time=end_time,
        lab_id=lab_id,
        idle_wattage=idle_wattage,
        standby_wattage=standby_wattage,
        tariff_per_kwh=tariff_per_kwh,
        currency=currency,
        co2_factor=co2_factor,
    )


@router.post("/analytics/energy/estimate", response_model=EnergyEstimationResponse)
@router.post("/energy/estimate", response_model=EnergyEstimationResponse)
def estimate_energy(
    payload: EnergyEstimationRequest,
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> EnergyEstimationResponse:
    """Estimates workstation energy consumption and potential avoided savings over an observation interval.

    Phase E2: Standalone, read-only calculation endpoint. Reuses EnergyEstimationService from Phase E1.
    Strictly read-only; never triggers shutdown, modifies state, or claims physical measurement without a meter.
    """
    try:
        # 1. Device Validation & Lab Authorization (if device_id supplied)
        device: Device | None = None
        if payload.device_id is not None:
            device = db.get(Device, payload.device_id)
            if device is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Device '{payload.device_id}' is not registered",
                )
            require_lab_access(
                session,
                device.lab_id or device.lab_name,
                db,
                resource_type="ENERGY_ESTIMATION",
                resource_id=payload.device_id,
            )

        if payload.use_telemetry and payload.device_id is None:
            raise HTTPException(
                status_code=400,
                detail="use_telemetry requires a registered device_id",
            )

        # 2. Tariff Resolution
        tariff: TariffConfig | None = None
        if payload.tariff_per_kwh is not None:
            tariff = TariffConfig(
                rate_per_kwh=payload.tariff_per_kwh,
                currency=payload.currency or "INR",
            )
        else:
            tariff = EnergyEstimationService.get_default_tariff()

        # 3. Determine Power Source and Calculate Consumption
        calc_result = None
        profile_note = ""

        # Case A: Explicit Hardware-Measured Power
        if payload.measured_power_watts is not None:
            calc_result = EnergyEstimationService.calculate_energy(
                power_watts=payload.measured_power_watts,
                duration_seconds=payload.duration_seconds,
                tariff=tariff,
                measurement_type=MeasurementType.MEASURED,
                power_method=PowerMethod.HARDWARE_MEASURED,
                is_calibrated=True,
            )
            profile_note = "Hardware-measured power input supplied. Calibrated physical measurement."

        # Case B: Telemetry Load Modeling
        elif payload.use_telemetry or (
            payload.device_id is not None
            and payload.power_watts is None
            and payload.state is None
        ):
            telemetry = (
                db.query(PCTelemetry)
                .filter_by(device_id=payload.device_id)
                .order_by(PCTelemetry.collected_at.desc())
                .first()
            )
            if telemetry is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Missing telemetry: device '{payload.device_id}' has no recorded telemetry to estimate power.",
                )

            # Check staleness: telemetry older than 60s or device offline
            now_utc = datetime.now(timezone.utc)
            col_at = (
                telemetry.collected_at
                if telemetry.collected_at.tzinfo
                else telemetry.collected_at.replace(tzinfo=timezone.utc)
            )
            telemetry_age_seconds = (now_utc - col_at).total_seconds()

            device_stale = False
            if device and device.last_seen_at:
                last_seen = (
                    device.last_seen_at
                    if device.last_seen_at.tzinfo
                    else device.last_seen_at.replace(tzinfo=timezone.utc)
                )
                if (now_utc - last_seen).total_seconds() > 60.0:
                    device_stale = True
            else:
                device_stale = True

            if telemetry_age_seconds > 60.0 or device_stale:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Stale telemetry: telemetry for device '{payload.device_id}' is "
                        f"{telemetry_age_seconds:.1f}s old (threshold: 60s). "
                        "Cannot estimate energy on unverified or stale data."
                    ),
                )

            calc_result = EnergyEstimationService.estimate_from_telemetry(
                telemetry=telemetry,
                duration_seconds=payload.duration_seconds,
                tariff=tariff,
            )
            profile_note = (
                "Telemetry load model interpolation between idle and active wattage. "
                "Illustrative engineering model, not calibrated device measurement."
            )

        # Case C: Explicit Custom Power Watts
        elif payload.power_watts is not None:
            calc_result = EnergyEstimationService.calculate_energy(
                power_watts=payload.power_watts,
                duration_seconds=payload.duration_seconds,
                tariff=tariff,
                measurement_type=MeasurementType.ESTIMATED,
                power_method=PowerMethod.PROFILE_CUSTOM,
                is_calibrated=False,
            )
            profile_note = "User-supplied power wattage. Uncalibrated estimate unless verified by independent meter."

        # Case D: Workstation State Profile
        elif payload.state is not None:
            calc_result = EnergyEstimationService.estimate_state_energy(
                state=payload.state,
                duration_seconds=payload.duration_seconds,
                tariff=tariff,
            )
            profile_note = (
                f"Estimated power from '{payload.state}' workstation state power profile. "
                "Illustrative engineering assumptions, not calibrated hardware measurements."
            )

        # Case E: Default Active Power Profile Fallback
        else:
            default_profile = EnergyEstimationService.get_default_power_profile()
            calc_result = EnergyEstimationService.calculate_energy(
                power_watts=default_profile.active_watts,
                duration_seconds=payload.duration_seconds,
                tariff=tariff,
                measurement_type=MeasurementType.ESTIMATED,
                power_method=PowerMethod.PROFILE_ACTIVE,
                is_calibrated=default_profile.is_calibrated,
            )
            profile_note = default_profile.description

        # 4. Hypothetical Potential Savings Calculation (if requested)
        potential_savings: PotentialSavingsEstimate | None = None
        if payload.target_power_watts is not None or payload.target_state is not None:
            target_watts: float
            target_method: PowerMethod

            if payload.target_power_watts is not None:
                target_watts = payload.target_power_watts
                target_method = PowerMethod.PROFILE_CUSTOM
            else:
                default_profile = EnergyEstimationService.get_default_power_profile()
                normalized_target = (payload.target_state or "").strip().upper()
                if normalized_target in {"SLEEP", "STANDBY"}:
                    target_watts = default_profile.sleep_watts
                    target_method = PowerMethod.PROFILE_SLEEP
                elif normalized_target in {"OFF", "SHUTDOWN", "POWER_OFF", "OFFLINE"}:
                    target_watts = default_profile.off_watts
                    target_method = PowerMethod.PROFILE_OFF
                elif normalized_target in {"IDLE", "LIKELY_UNUSED"}:
                    target_watts = default_profile.idle_watts
                    target_method = PowerMethod.PROFILE_IDLE
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Unrecognized target_state '{payload.target_state}': cannot resolve target power.",
                    )

            savings_result = EnergyEstimationService.calculate_potential_savings(
                current_estimated_power_watts=calc_result.power_watts,
                target_estimated_power_watts=target_watts,
                eligible_duration_seconds=payload.duration_seconds,
                tariff=tariff,
                current_method=calc_result.power_method,
                target_method=target_method,
                is_calibrated=False,
                assumptions_note=(
                    f"Hypothetical avoided power transitioning from {calc_result.power_watts:.1f}W "
                    f"({calc_result.power_method.value}) to {target_watts:.1f}W ({target_method.value})."
                ),
            )

            potential_savings = PotentialSavingsEstimate(
                eligible_duration_seconds=savings_result.eligible_duration_seconds,
                current_power_watts=savings_result.current_power_watts,
                target_power_watts=savings_result.target_power_watts,
                delta_power_watts=savings_result.delta_power_watts,
                potential_savings_kwh=savings_result.potential_savings_kwh,
                potential_cost_savings=savings_result.potential_cost_savings,
                currency=savings_result.currency,
                current_method=savings_result.current_method.value,
                target_method=savings_result.target_method.value,
                is_calibrated=savings_result.is_calibrated,
                assumptions_note=savings_result.assumptions_note,
            )

        # 5. Assemble and Return Response
        consumption = EnergyConsumptionEstimate(
            duration_seconds=calc_result.duration_seconds,
            power_watts=calc_result.power_watts,
            energy_kwh=calc_result.energy_kwh,
            cost=calc_result.cost,
            currency=calc_result.currency,
            measurement_type=calc_result.measurement_type.value,
            power_method=calc_result.power_method.value,
            is_calibrated=calc_result.is_calibrated,
            is_energy_measured=(calc_result.measurement_type == MeasurementType.MEASURED),
        )

        return EnergyEstimationResponse(
            device_id=payload.device_id,
            consumption=consumption,
            potential_savings=potential_savings,
            is_calibrated=calc_result.is_calibrated,
            profile_note=profile_note,
            read_only=True,
        )

    except EnergyDataQualityError as edqe:
        raise HTTPException(status_code=400, detail=str(edqe))
