# Phase 1 API

- `GET /health`
- `POST /api/v1/devices/register`
- `POST /api/v1/telemetry`
- `POST /api/v1/application-sessions`
- `POST /api/v1/activity`
- `GET /api/v1/devices/{device_id}`

All event endpoints require a previously registered device and return `202 Accepted` after persistence.
