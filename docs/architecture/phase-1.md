# Phase 1 Architecture

The agent owns collection and delivery orchestration. Monitoring modules return structured values and never make HTTP requests. `BackendClient` owns HTTP, retry/backoff, and JSONL buffering. Completed application sessions are emitted only when the active process changes, disappears, or the agent stops.

The backend exposes Pydantic contracts and persists through SQLAlchemy. `SMARTLAB_DATABASE_URL` selects PostgreSQL in deployment; the SQLite default makes local tests and development self-contained. Alembic is authoritative; application startup does not create schema tables.

The local JSONL buffer assigns each event an ID, preserves the oldest events, and rejects new events once `SMARTLAB_BUFFER_MAX_EVENTS` is reached. Failed replay does not append a second copy. The temporary mode selector defaults to USER / STUDENT MODE; administrator authorization is intentionally unavailable.

Phase 1 intentionally excludes typed content, keylogging, URLs, files, screenshots, webcam, microphone, IoT, shutdown automation, authentication, and ML.
