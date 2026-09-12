# Security

Phase 3 adds backend-verified administrator authentication, scrypt password hashing, opaque expiring sessions, generic credential failures, in-process rate limiting, RBAC dependencies, and access-event auditing. Passwords, tokens, and credentials are not logged or stored on the agent.

The Windows Service wrapper is optional and must be explicitly installed under a least-privilege service account with protected Windows ACLs. PostgreSQL credentials belong only in environment configuration. HTTPS is required for production deployment.

Phase 3.5 introduces an IPC boundary between the headless service and the interactive UI. The service acts as the security authority and strictly validates all incoming commands via a whitelist. The UI cannot forge authorization claims (`is_admin`, `role`). The Named Pipe transport enforces a DACL denying `NETWORK` access, allowing only the service account and interactive users.