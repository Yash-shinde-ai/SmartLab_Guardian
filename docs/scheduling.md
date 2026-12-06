# Laboratory Scheduling

Schedules belong to a lab and support a weekday or specific date, start/end times, name, description, and enabled state. `ScheduleEvaluator` returns `ACTIVE_SCHEDULE`, `POST_SCHEDULE`, `NO_SCHEDULE`, or `SCHEDULE_UNKNOWN`.

When a schedule ends, shutdown evaluation becomes permitted; it does not shut down every workstation. Each workstation is evaluated independently. Active work and uncertain state remain `KEEP_ON`.

Administrators manage schedules through authenticated backend APIs. The agent-side evaluator is deterministic and independent of physical hardware.

Laboratory scope is enforced server-side. `SUPER_ADMIN` may manage all labs, while `LAB_ADMIN` and `FACULTY` require an active `admin_lab_assignments` row for the target lab. `STUDENT` requests are denied. Cross-lab denials are recorded as authorization audit events.

## Scheduled browser activity

Smart Lab Intelligence uses the name of the saved backend schedule as the batch label. Times use the backend host's local clock. The browser endpoint accepts page reports only when one enabled schedule applies to the registered workstation's lab. The current demo Schedules screen keeps its edits in the browser session. For this pilot, save real sessions with the existing `POST /api/v1/labs/{lab_id}/schedules` endpoint.

1. Run the Alembic upgrade and restart the backend. Configure `SMARTLAB_BROWSER_HOSTS` with comma-separated approved hostnames and `SMARTLAB_BROWSER_TOKENS` with a JSON mapping of workstation IDs to unique tokens. Generate each token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. In a dedicated lab browser profile, load `browser-extension` as an unpacked Chrome extension. Open its setup screen and enter the backend address, the registered workstation ID, its browser token, and approved hostnames. The backend address uses HTTPS across machines. Local testing can use `http://127.0.0.1:8000`.
3. During an active session, open an approved page in the focused browser window. Check **Pages visited during lab sessions** under **Smart Lab Intelligence**. The page updates every 15 seconds.

The app reports that a page was open in the active tab. A video URL does not establish whether playback started or how much was watched.
