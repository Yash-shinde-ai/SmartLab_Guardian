# Administrator RBAC

Roles are `SUPER_ADMIN`, `LAB_ADMIN`, `FACULTY`, and `STUDENT`. The current protected example endpoint requires `SUPER_ADMIN`; other permission mappings can be added centrally through `require_roles` without trusting client flags.

- `SUPER_ADMIN`: institution-wide administration
- `LAB_ADMIN`: assigned laboratory administration
- `FACULTY`: authorized temporary laboratory controls
- `STUDENT`: no administrative privileges

Administrator mode is a temporary authorization state, not a separate monitoring process. Monitoring continues while an administrator session is active.