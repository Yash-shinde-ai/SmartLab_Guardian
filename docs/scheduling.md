# Laboratory Scheduling

Schedules belong to a lab and support a weekday or specific date, start/end times, name, description, subject and batch references, an optional Subject Teacher, and an optional workstation scope. `workstation_ids: []` means the schedule applies to every workstation in the lab. The creator is recorded server-side; clients cannot choose `created_by`.

Schedule clock times are interpreted in the backend host's local timezone for activity attribution. A specific date takes precedence; otherwise, a weekday is matched, and schedules with neither repeat daily. The start is inclusive and the end is exclusive.

When a schedule ends, shutdown evaluation becomes permitted; it does not shut down every workstation. Each workstation is evaluated independently. Active work and uncertain state remain `KEEP_ON`.

Administrators manage schedules through authenticated backend APIs. The agent-side evaluator is deterministic and independent of physical hardware.

Application-session and restricted-application security events are attributed at ingestion using the event timestamp, schedule, lab, and workstation scope. A single matching schedule's subject, batch, teacher, and schedule ID are stored with the event. An event without an unambiguous match receives `UNSCHEDULED_LAB_ACTIVITY`; no previous schedule or batch is carried forward, and student identity is never inferred from a workstation.
Pre-existing events are not backfilled because their historical schedule context cannot be established reliably.

The paginated `GET /api/v1/activity/reports` endpoint supports lab, workstation, schedule, subject, batch, event type, time-range, and scheduled/unscheduled filters. Only `SUPER_ADMIN` and `LAB_ADMIN` responses include a recorded Windows username; other roles receive `null`.

Laboratory scope is enforced server-side. `SUPER_ADMIN` may manage all labs. `LAB_ADMIN`, `LAB_ASSISTANT`, `SUBJECT_TEACHER`, and `FACULTY` require an active `admin_lab_assignments` row for the target lab. Subject Teachers see only their own schedules and attributed activity; Lab Assistants receive assigned-lab activity reports. `STUDENT` requests are denied. Cross-lab denials are recorded as authorization audit events.
