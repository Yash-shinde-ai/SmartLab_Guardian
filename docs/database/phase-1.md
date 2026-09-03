# Phase 1 Database

The initial schema contains `devices`, `device_sessions`, `application_usage`, `pc_telemetry`, and `workstation_state_history`. Event tables reference `devices`; application usage may reference `device_sessions`. PostgreSQL is the deployment database; SQLite is the test default. Alembic owns schema creation and upgrades.
