"""Background upkeep while the API runs.

Every SMARTLAB_MAINTENANCE_MINUTES (default 15):
* roll raw telemetry and activity older than SMARTLAB_RAW_RETENTION_DAYS (default 14) into hourly usage rows,
  then delete the raw rows, so the database stays small while long-term reports keep their history;
* expire instructor commands that were never confirmed;
* close help requests nobody resolved;
* take an encrypted backup every SMARTLAB_BACKUP_INTERVAL_HOURS when SMARTLAB_BACKUP_DIR is set.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models.models import PCTelemetry, WorkstationHourlyUsage, WorkstationStateHistory
from .database import SessionLocal

logger = logging.getLogger("smartlab.maintenance")
BATCH = 5000
ACTIVE_IDLE_SECONDS = 60


def _int_env(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _hour(value: datetime) -> datetime:
    value = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _bucket(db: Session, cache: dict, device_id: str, hour: datetime) -> WorkstationHourlyUsage:
    key = (device_id, hour)
    if key not in cache:
        row = db.get(WorkstationHourlyUsage, key) or db.scalar(select(WorkstationHourlyUsage).where(
            WorkstationHourlyUsage.device_id == device_id, WorkstationHourlyUsage.hour_start == hour.replace(tzinfo=None)))
        if row is None:
            row = WorkstationHourlyUsage(device_id=device_id, hour_start=hour, telemetry_samples=0, cpu_total=0.0,
                                         cpu_max=0.0, memory_total=0.0, activity_samples=0, active_samples=0)
            db.add(row)
        cache[key] = row
    return cache[key]


def roll_up(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Aggregate and delete raw rows older than the retention window. Safe to run repeatedly."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=_int_env("SMARTLAB_RAW_RETENTION_DAYS", 14, 1))
    moved = {"telemetry": 0, "activity": 0}
    while True:
        rows = db.scalars(select(PCTelemetry).where(PCTelemetry.collected_at < cutoff).order_by(PCTelemetry.id).limit(BATCH)).all()
        if not rows:
            break
        cache: dict = {}
        for row in rows:
            bucket = _bucket(db, cache, row.device_id, _hour(row.collected_at))
            bucket.telemetry_samples += 1
            bucket.cpu_total += row.cpu_percent or 0.0
            bucket.cpu_max = max(bucket.cpu_max, row.cpu_percent or 0.0)
            bucket.memory_total += row.memory_percent or 0.0
        db.execute(delete(PCTelemetry).where(PCTelemetry.id.in_([row.id for row in rows])))
        db.commit()
        moved["telemetry"] += len(rows)
    while True:
        rows = db.scalars(select(WorkstationStateHistory).where(WorkstationStateHistory.recorded_at < cutoff)
                          .order_by(WorkstationStateHistory.id).limit(BATCH)).all()
        if not rows:
            break
        cache = {}
        for row in rows:
            bucket = _bucket(db, cache, row.device_id, _hour(row.recorded_at))
            bucket.activity_samples += 1
            if row.idle_seconds is not None and row.idle_seconds < ACTIVE_IDLE_SECONDS:
                bucket.active_samples += 1
        db.execute(delete(WorkstationStateHistory).where(WorkstationStateHistory.id.in_([row.id for row in rows])))
        db.commit()
        moved["activity"] += len(rows)
    return moved


def run_once(now: datetime | None = None) -> dict:
    from ..api.command_center import expire_stale
    from ..api.help_requests import close_stale

    report: dict = {}
    with SessionLocal() as db:
        report["rolled_up"] = roll_up(db, now)
        report["expired_commands"] = expire_stale(db)
        close_stale(db, now or datetime.now(timezone.utc))
    return report


class MaintenanceWorker:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_backup: datetime | None = None

    def start(self) -> None:
        if os.getenv("SMARTLAB_MAINTENANCE_ENABLED", "1") == "0" or self._thread:
            return
        self._thread = threading.Thread(target=self._loop, name="smartlab-maintenance", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        interval = _int_env("SMARTLAB_MAINTENANCE_MINUTES", 15, 1) * 60
        self._stop.wait(30)  # let the server finish starting
        while not self._stop.is_set():
            try:
                report = run_once()
                if any(report["rolled_up"].values()) or report["expired_commands"]:
                    logger.info("Maintenance: %s", report)
                self._maybe_backup()
            except Exception:  # noqa: BLE001 - upkeep must never take the API down
                logger.exception("Maintenance run failed")
            self._stop.wait(interval)

    def _maybe_backup(self) -> None:
        directory = os.getenv("SMARTLAB_BACKUP_DIR", "").strip()
        if not directory:
            return
        now = datetime.now(timezone.utc)
        every = timedelta(hours=_int_env("SMARTLAB_BACKUP_INTERVAL_HOURS", 24, 1))
        if self._last_backup and now - self._last_backup < every:
            return
        from .backup import BackupError, create_backup
        from .config import DATABASE_URL
        from .observability import notify

        try:
            path = create_backup(DATABASE_URL, Path(directory), keep=_int_env("SMARTLAB_BACKUP_KEEP", 30, 1))
            logger.info("Encrypted backup written: %s", path)
        except (BackupError, OSError) as exc:
            logger.error("Scheduled backup failed: %s", exc)
            notify("backup-failed", f"Scheduled backup failed: {exc}")
        self._last_backup = now
