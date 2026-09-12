# Database Migration Strategy

## Fresh installation

1. Set `SMARTLAB_DATABASE_URL` to SQLite or PostgreSQL.
2. Run `py -3 -m alembic -c alembic.ini upgrade head`.
3. Start the application.

The application does not call `Base.metadata.create_all()`. Alembic is the only schema-creation path.

## Existing Phase 1 development database

The original development database used integer device-session IDs and did not contain event idempotency columns. Back up the database first. For disposable local data, use a new database file and run the fresh-installation steps. For data that must remain, write and review a dedicated data migration to map existing sessions and events to UUIDs before upgrading; this project does not delete, reset, or silently rewrite that database.

## Identity rules

Device sessions use client-generated UUIDs as their primary identity. Application usage references that UUID. Telemetry, activity, and application events carry unique event IDs so replaying a buffered request is idempotent.