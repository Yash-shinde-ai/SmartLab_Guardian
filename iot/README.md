# SmartLab Guardian IoT Integration

This directory contains the readiness package for an ESP32 DevKit V1 and
HLK-LD2410C mmWave presence sensor.

## Scope

This integration is currently documentation and simulator readiness work. It
does not:

- change the backend database schema;
- register or enable a real sensor;
- alter the existing webcam diagnostics endpoint;
- change authentication or WebSocket behavior;
- enable PC shutdown; or
- add the ESP32 presence result to a shutdown decision.

The implementation must remain fail-safe: sensor telemetry cannot authorize
shutdown unless a separate, approved hardware-provider integration is
implemented and validated.

## Documents

- [Architecture](docs/iot-architecture.md)
- [ESP32 protocol](docs/esp32-protocol.md)
- [Firmware plan](docs/esp32-firmware.md)
- [Wiring guide](docs/esp32-wiring.md)
- [Integration risks](docs/integration-risks.md)

## Existing repository assets reused

- The repository's `PRESENT`, `ABSENT`, and `UNKNOWN` presence vocabulary.
- The requirement that missing, stale, replayed, or uncertain sensor readings
  remain non-authoritative.
- The existing Agent epoch-seconds `recorded_at` timestamp contract.
- The existing 120-second telemetry freshness window and 300-second future
  clock-skew tolerance, without changing those settings.
- Existing privacy rules that prohibit images, documents, keystrokes, passwords,
  and user-identifying telemetry.

The existing diagnostics endpoint is
`POST /api/v1/diagnostics/presence`. It remains webcam-specific and ephemeral
and is not used or modified by this IoT readiness package.
