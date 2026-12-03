# IoT Presence Architecture

## Goal

This design introduces the ESP32 DevKit V1 and HLK-LD2410C as an optional
hardware presence source. The first implementation is observational and
isolated from shutdown authorization.

## Components

```text
HLK-LD2410C -> ESP32 UART -> Wi-Fi HTTP client -> FastAPI IoT router
                                                       |
                                                       v
                                              in-memory / future DB
                                                       |
                                                       v
                                      diagnostics and future decision integration
```

1. The HLK-LD2410C reports mmWave target data over UART.
2. The ESP32 validates and normalizes the sensor data.
3. The ESP32 generates UUID event IDs and epoch-second timestamps.
4. The ESP32 sends HTTP JSON to a dedicated `/api/v1/iot/*` route.
5. The backend validates registration, readings, ordering, duplicates, replay,
   heartbeat freshness, and clock skew.
6. A separate future task decides whether a verified hardware reading can enter
   workstation intelligence. No shutdown authority is granted in this phase.

## Identity and correlation

The payload distinguishes:

- `device_id`: the SmartLab workstation identity;
- `sensor_id`: a stable identity for the ESP32/LD2410C installation;
- `event_id`: a unique ID for each reading or heartbeat; and
- `recorded_at`: the ESP32 UTC epoch timestamp.

The ESP32 must retain stable configuration across reboots. Sensor identity must
not be derived only from MAC address changes or DHCP leasing.

## State model

- `PRESENT`: a valid target is detected.
- `ABSENT`: the sensor reports no target.
- `UNKNOWN`: sensor data, communication, validation, or freshness is uncertain.

The ESP32 should not collapse degraded or malformed sensor frames to `ABSENT`.

## Sensor reading data

The initial protocol carries only metadata:

- presence boolean;
- enumerated presence state;
- move/stationary distance or energy fields when supported;
- signal strength;
- firmware and uptime information.

Raw radar frames, samples, waveforms, images, Wi-Fi credentials, and personal
identifiers are never collected or transmitted.

## Heartbeats

The ESP32 sends heartbeat events independently of presence transitions. They
allow the backend to distinguish sensor loss from a valid absence reading.
A sensor is offline after 60 seconds without a fresh heartbeat.

## Failure behavior

Sensor, Wi-Fi, clock, and buffer failures fail closed:

- Reading malformed or out of range: reject or mark `UNKNOWN`; never infer
  presence from partially valid fields.
- Replay or delayed event: retain only after validation, but do not overwrite
  newer live state.
- Wi-Fi disconnected: buffer bounded event data locally and replay later.
- NTP unavailable: mark readings as uncertain or defer transmission rather than
  sending a fabricated timestamp.
- Backend unavailable: retain bounded buffered events.
- Buffer full: stop accepting old events safely and expose a local overflow
  indicator; never evict or silently duplicate newer events.

## Shutdown boundary

The existing `PresenceValidator` is the shutdown-authority boundary. ESP32
telemetry is not a trusted in-process presence provider merely because it
contains a device ID or state string. A future provider implementation would
require explicit approval, provider registration, health checks, freshness
checks, and separate hardware validation. It must remain coupled to no
shutdown execution by default.
