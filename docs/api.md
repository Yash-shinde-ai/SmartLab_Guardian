# API

Phase 2 adds:

- `POST /api/v1/web-activity`
- `POST /api/v1/file-activity`
- `GET /api/v1/devices/{device_id}/web-activity`
- `GET /api/v1/devices/{device_id}/file-activity`
- `GET /api/v1/devices/{device_id}/applications`

Web and file events require a registered device and matching device session. Reusing an event ID returns `already_accepted` without inserting a second record.

Administrator endpoints:

- `POST /api/v1/admin/access-attempt`
- `POST /api/v1/admin/access-attempt/{event_id}/cancel`
- `POST /api/v1/auth/admin/login`
- `POST /api/v1/auth/admin/logout`
- `GET /api/v1/admin/super-admin-check`

Login requires a pending access event and returns an expiring opaque bearer token. The backend verifies credentials and roles; the agent never validates passwords locally.

## Activity timestamps and freshness

The Agent sends `recorded_at` as finite, non-negative Unix epoch seconds. It
represents the event time as a UTC instant; the backend stores it as a
timezone-aware UTC datetime. The backend accepts events up to 300 seconds
ahead of its clock to allow clock skew, but such an event is fresh only while
its age is between -300 and 120 seconds.

The 120-second freshness window is shared by ingestion and workstation
intelligence. The Agent's default monitoring interval is 5 seconds, so the
window spans 24 collection intervals and allows for transient network delay.
The Agent marks buffered activity resends with `replayed: true`; those events
are retained for history but are never considered fresh or used to update live
workstation state. Older out-of-order events are likewise stored as not fresh.

For compatibility, `replayed` is optional and defaults to `false`. Older
Agents may omit `recorded_at`; those legacy events are retained using their
interaction and idle timestamps, remain not fresh, and produce a rate-limited
warning for that device.