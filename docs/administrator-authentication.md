# Administrator Authentication

Administrator access is verified by the FastAPI backend. Passwords are never stored locally or in plaintext. Password hashes use Python's `scrypt` implementation with a random salt. Login returns an opaque bearer token; only its SHA-256 digest is stored in `admin_sessions`.

The agent must create a pending access event before login. Login changes it to `AUTHORIZED` or `FAILED`; cancellation changes it to `CANCELLED`. Sessions expire after 30 minutes or can be logged out. Expired sessions cannot authorize requests.

Account provisioning is an out-of-band deployment operation through the server-side `AuthService.create_account` function. There is no public account-creation endpoint. Authentication fails safely when the backend is unavailable; there is no local password fallback.

The prototype rate-limits repeated failures per username in process memory. A multi-process deployment will require shared rate-limit storage before production.