# Energy Analytics

## What the values mean

The current implementation has no trusted hardware power-meter evidence.
Consumption, potential shutdown energy avoided, cost, and CO2 values are
estimates, not measurements or realized financial savings. A
`measured_power_watts` request value is caller-supplied and is therefore also
treated as an unverified estimate. Physical workstation power-off is always
reported as unverified by these endpoints.

Telemetry-based power uses CPU load to interpolate between the configured idle
and active power profile. It is still an estimate. A configured calibrated
profile does not turn an estimate into measured energy.

## Reporting periods and intervals

`GET /api/v1/analytics/energy` supports `today`, `week`, `month`, and `all`
through `time_range`, plus explicit ISO 8601 `start_time` and `end_time` bounds.
The dashboard's Custom period sends both bounds. Future end times and invalid
time ranges are rejected.

Application-usage and device-session intervals that overlap the report are
queried and clipped to the selected window. Open intervals are clipped at its
end. Missing start timestamps are ignored. Active sessions take precedence
over background application use; idle is the remaining part of the window only
when telemetry or an overlapping interval provides evidence within that
window. Intervals are merged to prevent overlap from being counted twice.
Evidence entirely outside a reporting window does not qualify the device for
estimated consumption in that window.

Shutdown savings use completed, non-simulated OS-accepted shutdown commands.
The eligible interval ends at the next observed telemetry/session activity or
at a bounded 12-hour cap, whichever comes first, and is clipped to the report.
Overlapping shutdown intervals are merged. A command or telemetry silence does
not verify that hardware physically powered off.

## Formulas and power profile

```text
estimated_energy_kwh = estimated_watts * duration_seconds / 3_600_000
estimated_cost = estimated_energy_kwh * tariff_per_kwh
potential_energy_avoided_kwh =
    max(0, idle_watts - standby_watts) * eligible_seconds / 3_600_000
potential_cost_avoided = potential_energy_avoided_kwh * tariff_per_kwh
```

Default illustrative profile values are active/background 120 W, idle 65 W,
sleep 2 W, and off 1 W. Configure them with:

- `SMARTLAB_POWER_ACTIVE_WATTS`
- `SMARTLAB_POWER_IDLE_WATTS`
- `SMARTLAB_POWER_SLEEP_WATTS`
- `SMARTLAB_POWER_OFF_WATTS`
- `SMARTLAB_POWER_PROFILE_NAME`
- `SMARTLAB_POWER_IS_CALIBRATED`

These are model assumptions unless replaced with trustworthy measurement
evidence. The estimation API currently has no trusted meter ingestion path.

## Tariff configuration

No electricity price is invented when a tariff is unset. Cost fields are
`null` and the dashboard displays cost as unavailable while continuing to
display modeled energy.

Set `SMARTLAB_TARIFF_PER_KWH` and optionally `SMARTLAB_TARIFF_CURRENCY`
(three-letter ISO currency code; defaults to `INR` when a rate is configured).
An explicit request tariff overrides the environment tariff; when only the
currency is overridden, the configured rate is retained. The accepted rate
must be finite, non-negative, and no greater than 10,000 per kWh. The summary
analytics API and estimator use the same resolver.

## API and authorization

- `GET /api/v1/analytics/energy` is available to `SUPER_ADMIN`, `LAB_ADMIN`,
  and `FACULTY` roles. Lab and device filters are checked against the
  administrator's authorized lab scope.
- `POST /api/v1/analytics/energy/admin-estimate` is the dashboard estimator.
  It requires an authorized administrator role and validates the selected
  device's lab access when `device_id` is supplied.
- `POST /api/v1/analytics/energy/estimate` and its `/api/v1/energy/estimate`
  alias remain device-token authenticated for workstation/device clients.
  Device-token authentication and enrollment requirements are not weakened.

The estimator routes are read-only and do not dispatch shutdown commands.
`physically_verified_power_off` is false unless a future independent
verification mechanism is implemented.

The summary response retains existing energy/savings fields and includes
modeled consumption totals, costs, durations, granularity series, and
device-level values. `estimated_cost` is the cost of modeled consumption;
`total_cost_saved`/`total_potential_cost_avoided` are separate potential
shutdown-cost estimates.

## Deployment configuration

Configure the tariff only with an approved local rate and matching currency.
Review the illustrative power profile and calibration declaration for the
deployment. Keep `SMARTLAB_SHUTDOWN_ENABLED=false` and
`SMARTLAB_SHUTDOWN_EXECUTION_ENABLED=false` unless shutdown execution is
separately approved and reviewed. No database migration is required for these
Energy Analytics changes. Do not treat modeled outputs as utility-bill data.
