import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.models import (
    ActivityAttribution,
    BrowserVisit,
    FileActivity,
    SecurityEvent,
    WebActivity,
    WorkstationSecurityEvent,
)

logger = logging.getLogger("backend.security_retention")
RETENTION_INTERVAL_SECONDS = 24 * 60 * 60


def configured_retention_days() -> int:
    raw_days = os.getenv("SMARTLAB_SECURITY_EVENT_RETENTION_DAYS", "30")
    try:
        days = int(raw_days)
    except ValueError as exc:
        raise ValueError("SMARTLAB_SECURITY_EVENT_RETENTION_DAYS must be a positive integer") from exc
    if days <= 0:
        raise ValueError("SMARTLAB_SECURITY_EVENT_RETENTION_DAYS must be a positive integer")
    return days


def _configured_days_env(env_name: str, default_days: int = 30) -> int:
    raw = os.getenv(env_name, str(default_days))
    try:
        days = int(raw)
    except ValueError:
        return default_days
    return days if days > 0 else default_days


def delete_expired_activity_events(
    db: Session,
    *,
    now: datetime | None = None,
    web_retention_days: int | None = None,
    file_retention_days: int | None = None,
) -> int:
    """Purge expired web_activity and file_activity rows per configurable retention windows."""
    web_days = web_retention_days if web_retention_days is not None else _configured_days_env("SMARTLAB_WEB_ACTIVITY_RETENTION_DAYS", 30)
    file_days = file_retention_days if file_retention_days is not None else _configured_days_env("SMARTLAB_FILE_ACTIVITY_RETENTION_DAYS", 30)
    if web_days <= 0 or file_days <= 0:
        raise ValueError("retention days must be positive")
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None or now_utc.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    utc_now = now_utc.astimezone(timezone.utc)
    web_cutoff = utc_now - timedelta(days=web_days)
    file_cutoff = utc_now - timedelta(days=file_days)

    deleted = (
        db.query(WebActivity)
        .filter(WebActivity.timestamp < web_cutoff)
        .delete(synchronize_session=False)
    )
    deleted += (
        db.query(FileActivity)
        .filter(FileActivity.timestamp < file_cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted


def delete_expired_security_events(
    db: Session,
    *,
    now: datetime | None = None,
    retention_days: int | None = None,
) -> int:
    days = configured_retention_days() if retention_days is None else retention_days
    if days <= 0:
        raise ValueError("retention_days must be positive")
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None or now_utc.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    cutoff = now_utc.astimezone(timezone.utc) - timedelta(days=days)
    db.query(ActivityAttribution).filter(
        ActivityAttribution.source_type.in_(("SECURITY_EVENT", "WORKSTATION_SECURITY_EVENT")),
        ActivityAttribution.received_at < cutoff,
    ).delete(synchronize_session=False)
    deleted = (
        db.query(SecurityEvent)
        .filter(SecurityEvent.received_at < cutoff)
        .delete(synchronize_session=False)
    )
    deleted += (
        db.query(WorkstationSecurityEvent)
        .filter(WorkstationSecurityEvent.recorded_at < cutoff)
        .delete(synchronize_session=False)
    )
    deleted += (
        db.query(BrowserVisit)
        .filter(BrowserVisit.recorded_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted


def cleanup_expired_security_events(retention_days: int) -> int:
    with SessionLocal() as db:
        deleted = delete_expired_security_events(db, retention_days=retention_days)
        deleted += delete_expired_activity_events(db)
        return deleted


async def run_security_event_retention(retention_days: int) -> None:
    while True:
        try:
            deleted = await asyncio.to_thread(cleanup_expired_security_events, retention_days)
            logger.info("Security event retention removed %d expired records", deleted)
        except Exception:
            logger.exception("Security event retention run failed")
        await asyncio.sleep(RETENTION_INTERVAL_SECONDS)
