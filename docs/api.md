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