# Administrator RBAC

Roles are `SUPER_ADMIN`, `LAB_ADMIN`, `LAB_ASSISTANT`, `SUBJECT_TEACHER`, `FACULTY`, and `STUDENT`. Roles use the existing `AdminAccount` and `AdminSession` authentication; no parallel authentication system is used.

- `SUPER_ADMIN`: institution-wide administration and reports
- `LAB_ADMIN`: assigned laboratory administration and reports
- `LAB_ASSISTANT`: activity reports for assigned laboratories
- `SUBJECT_TEACHER`: own schedules and practical activity in assigned laboratories
- `FACULTY`: existing scoped operational access
- `STUDENT`: no administrative privileges

Windows usernames recorded for security events are returned only to `SUPER_ADMIN` and `LAB_ADMIN`. Lab Assistants, Subject Teachers, and Faculty receive a redacted `subject_username`.

Administrator mode is a temporary authorization state, not a separate monitoring process. Monitoring continues while an administrator session is active.