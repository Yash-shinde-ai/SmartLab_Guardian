# Laboratory Scheduling

Schedules belong to a lab and support a weekday or specific date, start/end times, name, description, and enabled state. `ScheduleEvaluator` returns `ACTIVE_SCHEDULE`, `POST_SCHEDULE`, `NO_SCHEDULE`, or `SCHEDULE_UNKNOWN`.

When a schedule ends, shutdown evaluation becomes permitted; it does not shut down every workstation. Each workstation is evaluated independently. Active work and uncertain state remain `KEEP_ON`.

Administrators manage schedules through authenticated backend APIs. The agent-side evaluator is deterministic and independent of physical hardware.

Laboratory scope is enforced server-side. `SUPER_ADMIN` may manage all labs, while `LAB_ADMIN` and `FACULTY` require an active `admin_lab_assignments` row for the target lab. `STUDENT` requests are denied. Cross-lab denials are recorded as authorization audit events.
