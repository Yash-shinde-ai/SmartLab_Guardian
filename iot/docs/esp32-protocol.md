# ESP32 to Backend Communication Protocol

## Transport

The ESP32 communicates with FastAPI over Wi-Fi using HTTP/JSON:

- Content type: `application/json`
- HTTPS is recommended for production.
- HTTP may be used on an isolated local development network.
- Backend responses are acknowledged or return validation status.
- Requests have a short client timeout, such as 3 seconds.
- Retries use bounded exponential backoff and a bounded local event buffer.

The protocol is independent of the existing webcam diagnostics endpoint.
Proposed endpoints are:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/iot/sensors/register` | Register a stable sensor identity |
| `POST` | `/api/v1/iot/presence-readings` | Send a sensor reading |
| `POST` | `/api/v1/iot/sensors/{sensor_id}/heartbeat` | Send sensor health information |

No WebSocket endpoint is required for ESP32 delivery.

## Timestamp contract

`recorded_at` is a finite, non-negative Unix epoch timestamp in seconds.
It represents UTC even though it is a numeric value. The ESP32 should obtain
the current time through NTP after Wi-Fi connection and reject or hold readings
until a valid UTC clock is available.

The existing Agent contract is epoch seconds, not ISO 8601. Initial IoT
integration should remain compatible with that contract. A future revision may
accept ISO timestamps explicitly, but the ESP32 implementation must send epoch
seconds.

## Full sensor registration payload

```json
{
  "sensor_id": "LD2410C-ESP32-001",
  "device_id": "PC-01",
  "sensor_type": "HLK-LD2410C",
  "firmware_version": "1.0.0",
  "recorded_at": 1764736500.125,
  "replayed": false
}
```

### Registration fields

| Field | Type | Required | Rules |
|---|---|---:|---|
| `sensor_id` | string | yes | 1–100 characters; stable uppercase/lowercase identifier |
| `device_id` | string | yes | 1–100 characters; must match a registered workstation |
| `sensor_type` | string | yes | Exact string `HLK-LD2410C` |
| `firmware_version` | string | no | 1–100 characters |
| `recorded_at` | epoch seconds | yes | Finite, non-negative, no more than 300 seconds future |
| `replayed` | boolean | no | Defaults to `false` |

## Full presence-reading payload

```json
{
  "device_id": "PC-01",
  "sensor_id": "LD2410C-ESP32-001",
  "event_id": "3d8cf119-4f4d-4f8e-a6d4-4a0a4b8c2e77",
  "recorded_at": 1764736500.125,
  "replayed": false,
  "presence_detected": true,
  "presence_state": "PRESENT",
  "moving_distance_cm": 85,
  "stationary_distance_cm": 95,
  "moving_energy": 42,
  "stationary_energy": 18,
  "detection_distance_cm": 95,
  "signal_rssi_dbm": -62,
  "firmware_version": "1.0.0",
  "uptime_seconds": 3600.0
}
```

### Presence-reading fields

| Field | Type | Required | Rules |
|---|---|---:|---|
| `device_id` | string | yes | 1–100 characters |
| `sensor_id` | string | yes | 1–100 characters |
| `event_id` | UUID string | yes | 36-character UUID in normal string form |
| `recorded_at` | epoch seconds | yes | Finite, non-negative, no more than 300 seconds future |
| `replayed` | boolean | no | Defaults to `false`; replayed readings are never fresh |
| `presence_detected` | boolean | yes | Must agree with `presence_state` |
| `presence_state` | enum string | yes | Exactly `PRESENT`, `ABSENT`, or `UNKNOWN` |
| `moving_distance_cm` | integer | no | 0–1200 cm |
| `stationary_distance_cm` | integer | no | 0–1200 cm |
| `moving_energy` | integer | no | 0–100 |
| `stationary_energy` | integer | no | 0–100 |
| `detection_distance_cm` | integer | no | 0–1200 cm |
| `signal_rssi_dbm` | integer | no | -127 to 0 dBm |
| `firmware_version` | string | no | 1–100 characters |
| `uptime_seconds` | number | no | Finite, 0 or greater |

The HLK-LD2410C fields are engineering diagnostics, not confidence percentages.
Ranges must be checked against the final firmware mode and supported model
variant. Unknown or unavailable values must be omitted or `null`, not replaced
with zero.

### Presence consistency

- `PRESENT` requires `presence_detected: true`.
- `ABSENT` requires `presence_detected: false`.
- `UNKNOWN` requires `presence_detected: false` and no claim of confirmed
  absence.
- `UNKNOWN` must be retained as a diagnostic state and never converted to
  `ABSENT` for a shutdown decision.

## Full heartbeat payload

The heartbeat route's path also carries `sensor_id`. The body is:

```json
{
  "device_id": "PC-01",
  "event_id": "ac5ebcbe-6f2f-4cfc-8fce-7a1e9ec31c21",
  "recorded_at": 1764736500.125,
  "replayed": false,
  "firmware_version": "1.0.0",
  "uptime_seconds": 3600.0,
  "signal_rssi_dbm": -62,
  "sensor_health": "HEALTHY"
}
```

| Field | Type | Required | Rules |
|---|---|---:|---|
| `device_id` | string | yes | 1–100 characters |
| `event_id` | UUID string | yes | Unique heartbeat event ID |
| `recorded_at` | epoch seconds | yes | Finite, non-negative, no more than 300 seconds future |
| `replayed` | boolean | no | Defaults to `false` |
| `firmware_version` | string | no | 1–100 characters |
| `uptime_seconds` | number | no | Finite, 0 or greater |
| `signal_rssi_dbm` | integer | no | -127 to 0 dBm |
| `sensor_health` | enum string | yes | `HEALTHY`, `DEGRADED`, `UNAVAILABLE`, or `UNKNOWN` |

A heartbeat never asserts presence. It only updates sensor availability.

## HTTP responses

Reading, heartbeat, and registration endpoints should use:

| HTTP status | Meaning |
|---|---|
| `202 Accepted` | Valid event stored or accepted |
| `200 OK` | Existing resource registration is idempotent |
| `422 Unprocessable Entity` | Clear Pydantic or range validation error |
| `404 Not Found` | Device or sensor is not registered |
| `409 Conflict` | Duplicate stable identity has incompatible metadata |
| `503 Service Unavailable` | Backend or persistence unavailable |

Idempotent event delivery returns `{"status":"already_accepted"}`. It must not
create a second database row.

## Validation and freshness rules

The server computes age as:

```text
age_seconds = server_now_utc_epoch - recorded_at
```

An event is fresh only when:

```text
-300 <= age_seconds <= 120
```

Additional rules:

- More than 300 seconds in the future is a `422`.
- Future timestamps inside the 300-second skew tolerance are accepted but
  treated using the same age formula.
- Events older than 120 seconds are stored and marked non-fresh.
- Replay payloads are stored where applicable but always marked non-fresh.
- Out-of-order readings cannot replace a newer live reading.
- Missing `recorded_at` is invalid for ESP32 sensor payloads.
- `NaN`, infinity, booleans masquerading as numbers, negative epochs, and
  timestamp strings are invalid.
- Invalid payloads return field-specific 422 detail rather than silently
  accepting defaults.
- An event ID duplicated with an identical payload is acknowledged and not
  inserted twice.
- An event ID duplicated with a conflicting payload is rejected or requires
  explicit conflict handling; it must never overwrite the original event.

## Replay behavior

The ESP32 buffer stores the original payload, event ID, and original
`recorded_at`. On delivery after recovery, it sends the copied payload with
`replayed: true`, never changing or mutating the buffered copy.

The backend:

- stores replayed events;
- preserves no-loss semantics;
- never marks replayed readings as fresh;
- never uses replayed readings for live status or shutdown decisions;
- preserves duplicate protection even after replay.

## Heartbeat offline threshold

The ESP32 sensor offline threshold is 60 seconds.

This differs deliberately from the existing PC-device offline threshold,
which is also 60 seconds. The thresholds are intentionally separate policy
settings: a sensor heartbeat can become stale within a second 60-second
window, even if the workstation PC remains actively connected, and the PC
device can become offline independently of sensor health.

For sensor readings, 60 seconds provides a short grace period for Wi-Fi
hiccups and one or two expected heartbeat intervals. It must not be inferred
from the PC telemetry threshold or used to convert absence into a live
shutdown signal. If heartbeat delivery is inconsistent, the sensor is marked
`UNKNOWN` or offline and not `ABSENT`.

Recommended heartbeat interval: 10 seconds, with 60 seconds as the stale
threshold. The threshold is configurable only as a named setting; this protocol
does not change the existing PC offline threshold.

## Buffering behavior

The ESP32 buffer should:

- persist events across reboot;
- use a bounded capacity;
- preserve event IDs and original timestamps;
- use `replayed: true` only on the outbound copy;
- stop retransmission after delivery success or a permanent validation error;
- retain transient network failures;
- avoid replacing newer live events during replay.
