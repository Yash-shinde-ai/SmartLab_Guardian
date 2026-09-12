# Database

Migration `002_activity_monitoring` adds `web_activity`, `file_activity`, and `application_usage.application_name`. New activity tables have unique event IDs and foreign keys to both `devices` and `device_sessions`.

Use `SMARTLAB_DATABASE_URL` for both the application and Alembic. Run `py -3 -m alembic -c alembic.ini upgrade head` before startup; application import never creates tables.