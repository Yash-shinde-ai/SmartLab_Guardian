from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import logging
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, desc, func, or_
from sqlalchemy.orm import Session

from ..core.database import commit_with_rollback
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    AuthorizationAuditEvent,
    Device,
    FileActivity,
    Lab,
    MonitoringPolicy,
    WebActivity,
)
from ..schemas.monitoring import (
    ClassificationBreakdownRow,
    DomainAnalyticsRow,
    FileActivityItem,
    FileActivityListResponse,
    FileActivitySummary,
    MonitoringAnalyticsResponse,
    PolicyDisclosureSummary,
    TrendBucketRow,
    WebActivityItem,
    WebActivityListResponse,
)

logger = logging.getLogger("backend.activity_monitoring")

SENSITIVE_QUERY_KEYS = frozenset({
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "code",
    "state",
    "session",
    "session_id",
    "sid",
    "password",
    "passwd",
    "pwd",
    "secret",
    "key",
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "jwt",
    "cookie",
    "otp",
    "pin",
    "ssn",
})

ACADEMIC_HOSTS = frozenset({
    "scholar.google.com",
    "arxiv.org",
    "ieee.org",
    "ieeexplore.ieee.org",
    "acm.org",
    "dl.acm.org",
    "coursera.org",
    "edx.org",
    "khanacademy.org",
    "nptel.ac.in",
    "swayam.gov.in",
    "geeksforgeeks.org",
    "w3schools.com",
    "developer.mozilla.org",
    "docs.python.org",
    "numpy.org",
    "pandas.pydata.org",
    "pytorch.org",
    "tensorflow.org",
    "stackoverflow.com",
    "stackexchange.com",
    "wikipedia.org",
    "en.wikipedia.org",
    "brilliant.org",
    "overleaf.com",
    "springer.com",
    "sciencedirect.com",
    "pubmed.ncbi.nlm.nih.gov",
    "mit.edu",
    "stanford.edu",
})

PRODUCTIVITY_HOSTS = frozenset({
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "colab.research.google.com",
    "docs.google.com",
    "drive.google.com",
    "classroom.google.com",
    "notion.so",
    "figma.com",
    "office.com",
    "portal.office.com",
    "microsoftonline.com",
    "leetcode.com",
    "hackerrank.com",
    "replit.com",
    "kaggle.com",
    "codepen.io",
    "codesandbox.io",
    "localhost",
    "127.0.0.1",
})

NON_ACADEMIC_HOSTS = frozenset({
    "youtube.com",
    "youtu.be",
    "netflix.com",
    "twitch.tv",
    "instagram.com",
    "facebook.com",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "reddit.com",
    "discord.com",
    "spotify.com",
    "store.steampowered.com",
    "epicgames.com",
    "primevideo.com",
    "hotstar.com",
    "cricbuzz.com",
    "espncricinfo.com",
})

_STATUS_RANK = {
    "RECORDED": 0,
    "ACTIVE": 0,
    "PAUSED": 1,
    "IDLE": 1,
    "INTERRUPTED": 2,
    "COMPLETED": 2,
    "BLOCKED": 3,
}

_WIN_USER_RE = re.compile(r"([A-Za-z]:\\+Users\\+)([^\\]+)", re.IGNORECASE)
_POSIX_USER_RE = re.compile(r"(/(?:Users|home)/)([^/]+)", re.IGNORECASE)


def as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def from_ts(ts: float | None, fallback: datetime | None = None) -> datetime | None:
    if ts is None:
        return fallback
    val = float(ts)
    if val > 1e12:
        val /= 1000.0
    return datetime.fromtimestamp(val, timezone.utc)


def domain_matches(domain: str | None, patterns: list[str] | tuple[str, ...] | set[str]) -> bool:
    host = (domain or "").strip().lower().rstrip(".")
    if not host:
        return False
    for pat in patterns:
        cleaned = str(pat or "").strip().lower().lstrip("*.")
        if not cleaned:
            continue
        if host == cleaned or host.endswith(f".{cleaned}"):
            return True
    return False


def classify_domain(
    domain: str | None,
    *,
    restricted_domains: list[str] | tuple[str, ...] | set[str] = (),
    explicit_classification: str | None = None,
) -> str:
    if explicit_classification and explicit_classification.upper() == "RESTRICTED":
        return "RESTRICTED"
    host = (domain or "").strip().lower().rstrip(".")
    if not host:
        return "NEUTRAL"
    if restricted_domains and domain_matches(host, restricted_domains):
        return "RESTRICTED"
    if host.endswith(".edu") or ".ac." in host or domain_matches(host, ACADEMIC_HOSTS):
        return "ACADEMIC"
    if domain_matches(host, PRODUCTIVITY_HOSTS):
        return "PRODUCTIVITY"
    if domain_matches(host, NON_ACADEMIC_HOSTS):
        return "NON_ACADEMIC"
    if explicit_classification and explicit_classification.upper() in {
        "ACADEMIC",
        "PRODUCTIVITY",
        "NEUTRAL",
        "NON_ACADEMIC",
        "RESTRICTED",
    }:
        return explicit_classification.upper()
    return "NEUTRAL"


def sanitize_web_url(
    *,
    raw_full_url: str | None = None,
    raw_domain: str | None = None,
    raw_url_path: str | None = None,
    raw_title: str | None = None,
    capture_full_url: bool = True,
    privacy_excluded_domains: list[str] | tuple[str, ...] = (),
) -> dict[str, str | None]:
    domain = (raw_domain or "").strip().lower().rstrip(".") or None
    clean_path = (raw_url_path or "").strip() or None
    clean_full = (raw_full_url or "").strip() or None
    clean_title = " ".join((raw_title or "").split()).strip()[:512] or None

    if clean_full:
        try:
            parsed = urlsplit(clean_full)
        except ValueError:
            clean_full = None
            parsed = None
        if parsed is not None:
            scheme = (parsed.scheme or "").lower()
            if scheme not in {"http", "https"} or not parsed.hostname:
                clean_full = None
            else:
                domain = parsed.hostname.lower().rstrip(".")
                clean_params = [
                    (k, v)
                    for k, v in parse_qsl(parsed.query, keep_blank_values=False)
                    if k.strip().lower() not in SENSITIVE_QUERY_KEYS
                ]
                query = urlencode(clean_params)
                path = parsed.path or "/"
                clean_path = (f"{path}?{query}" if query else path)[:2048]
                netloc = domain if parsed.port is None else f"{domain}:{parsed.port}"
                clean_full = urlunsplit((scheme, netloc, path, query, ""))[:2048]

    if clean_path and "?" in clean_path:
        path_only, query_only = clean_path.split("?", 1)
        clean_params = [
            (k, v)
            for k, v in parse_qsl(query_only, keep_blank_values=False)
            if k.strip().lower() not in SENSITIVE_QUERY_KEYS
        ]
        query = urlencode(clean_params)
        clean_path = (f"{path_only or '/'}?{query}" if query else (path_only or "/"))[:2048]

    if domain and privacy_excluded_domains and domain_matches(domain, privacy_excluded_domains):
        return {
            "domain": domain[:255],
            "url_path": None,
            "full_url": None,
            "page_title": None,
        }

    if not capture_full_url:
        return {
            "domain": domain[:255] if domain else None,
            "url_path": None,
            "full_url": None,
            "page_title": clean_title,
        }

    return {
        "domain": domain[:255] if domain else None,
        "url_path": clean_path,
        "full_url": clean_full,
        "page_title": clean_title,
    }


def redact_path_for_role(path_str: str | None, can_view_username: bool) -> str | None:
    if path_str is None or can_view_username:
        return path_str
    masked = _WIN_USER_RE.sub(r"\1[redacted]", path_str)
    masked = _POSIX_USER_RE.sub(r"\1[redacted]", masked)
    return masked


def split_csv_list(raw: str | None) -> list[str]:
    return [item.strip() for item in (raw or "").split(",") if item and item.strip()]


def record_web_activity_event(
    db: Session,
    payload: Any,
    device: Device,
    *,
    policy: MonitoringPolicy | None = None,
    lab: Lab | None = None,
    fallback_session_id: str | None = None,
) -> str:
    if db.query(WebActivity).filter_by(event_id=payload.event_id).first() is not None:
        return "already_accepted"

    capture_full = bool(getattr(policy, "capture_full_url", True)) if policy is not None else True
    privacy_excluded = split_csv_list(getattr(policy, "privacy_excluded_domains", "")) if policy is not None else []
    restricted_domains = set(split_csv_list(getattr(policy, "restricted_domains", "") if policy is not None else ""))
    if lab is not None and lab.exam_mode:
        restricted_domains |= set(split_csv_list(lab.exam_restricted_domains))

    raw_full = getattr(payload, "full_url", None) or getattr(payload, "url", None)
    sanitized = sanitize_web_url(
        raw_full_url=raw_full,
        raw_domain=getattr(payload, "domain", None),
        raw_url_path=getattr(payload, "url_path", None),
        raw_title=getattr(payload, "page_title", None),
        capture_full_url=capture_full,
        privacy_excluded_domains=privacy_excluded,
    )

    event_ts = from_ts(payload.timestamp) or datetime.now(timezone.utc)
    started_dt = from_ts(getattr(payload, "visit_started_at", None), event_ts)
    last_act_dt = from_ts(getattr(payload, "last_activity_at", None), event_ts)
    ended_dt = from_ts(getattr(payload, "ended_at", None), None)
    active_s = max(0.0, float(getattr(payload, "active_duration_seconds", None) or 0.0))
    inactive_s = max(0.0, float(getattr(payload, "inactive_duration_seconds", None) or 0.0))
    idle_s = max(0.0, float(getattr(payload, "idle_duration_seconds", None) or 0.0))
    total_s = round(
        max(active_s + inactive_s + idle_s, float(getattr(payload, "total_duration_seconds", None) or 0.0)),
        2,
    )
    incoming_status = str(getattr(payload, "status", "RECORDED") or "RECORDED").strip().upper()[:24]
    incoming_event_type = str(getattr(payload, "event_type", "PAGE_VISIT") or "PAGE_VISIT").strip().upper()[:32]
    collector = str(getattr(payload, "collector", "agent_process") or "agent_process").strip()[:32]
    classification = classify_domain(
        sanitized["domain"],
        restricted_domains=restricted_domains,
        explicit_classification=getattr(payload, "classification", None),
    )

    visit_id = (getattr(payload, "visit_id", None) or "").strip() or None
    existing_visit = db.query(WebActivity).filter_by(visit_id=visit_id).first() if visit_id else None
    if existing_visit is not None:
        if existing_visit.device_id != device.device_id:
            raise HTTPException(status_code=409, detail="visit_id belongs to a different workstation")

        existing_ts = as_utc(existing_visit.timestamp) or event_ts
        is_newer_or_equal = event_ts >= existing_ts
        if is_newer_or_equal:
            existing_visit.event_id = payload.event_id
            existing_visit.timestamp = event_ts
            if sanitized["page_title"]:
                existing_visit.page_title = sanitized["page_title"]
            if sanitized["url_path"]:
                existing_visit.url_path = sanitized["url_path"]
            if sanitized["full_url"]:
                existing_visit.full_url = sanitized["full_url"]
            existing_visit.event_type = incoming_event_type

        if started_dt is not None:
            prev_start = as_utc(existing_visit.visit_started_at)
            existing_visit.visit_started_at = min(prev_start, started_dt) if prev_start else started_dt
        if last_act_dt is not None:
            prev_last = as_utc(existing_visit.last_activity_at)
            existing_visit.last_activity_at = max(prev_last, last_act_dt) if prev_last else last_act_dt

        existing_visit.active_duration_seconds = round(
            max(float(existing_visit.active_duration_seconds or 0.0), active_s),
            2,
        )
        existing_visit.inactive_duration_seconds = round(
            max(float(existing_visit.inactive_duration_seconds or 0.0), inactive_s),
            2,
        )
        existing_visit.idle_duration_seconds = round(
            max(float(existing_visit.idle_duration_seconds or 0.0), idle_s),
            2,
        )
        existing_visit.total_duration_seconds = round(
            max(
                float(existing_visit.total_duration_seconds or 0.0),
                existing_visit.active_duration_seconds
                + existing_visit.inactive_duration_seconds
                + existing_visit.idle_duration_seconds,
                total_s,
            ),
            2,
        )
        if _STATUS_RANK.get(incoming_status, 0) >= _STATUS_RANK.get(existing_visit.status, 0):
            existing_visit.status = incoming_status
        if ended_dt is not None and _STATUS_RANK.get(existing_visit.status, 0) >= 2:
            prev_end = as_utc(existing_visit.ended_at)
            existing_visit.ended_at = max(prev_end, ended_dt) if prev_end else ended_dt
        if classification == "RESTRICTED":
            existing_visit.classification = "RESTRICTED"
        if not existing_visit.subject_username and getattr(payload, "subject_username", None):
            existing_visit.subject_username = str(payload.subject_username).strip()[:120] or None
        commit_with_rollback(db)
        return "accepted"

    resolved_session_id = getattr(payload, "device_session_id", None) or fallback_session_id
    db.add(
        WebActivity(
            event_id=payload.event_id,
            visit_id=visit_id,
            device_id=device.device_id,
            device_session_id=resolved_session_id,
            browser=str(payload.browser or "Chrome")[:50],
            domain=sanitized["domain"],
            url_path=sanitized["url_path"],
            full_url=sanitized["full_url"],
            page_title=sanitized["page_title"],
            event_type=incoming_event_type,
            visit_started_at=started_dt,
            last_activity_at=last_act_dt,
            ended_at=ended_dt,
            active_duration_seconds=round(active_s, 2),
            inactive_duration_seconds=round(inactive_s, 2),
            idle_duration_seconds=round(idle_s, 2),
            total_duration_seconds=total_s,
            classification=classification,
            status=incoming_status,
            subject_username=(str(payload.subject_username).strip()[:120] or None)
            if getattr(payload, "subject_username", None)
            else None,
            tab_id=getattr(payload, "tab_id", None),
            window_id=getattr(payload, "window_id", None),
            collector=collector,
            timestamp=event_ts,
        )
    )
    commit_with_rollback(db)
    return "accepted"


def record_file_activity_event(db: Session, payload: Any) -> str:
    if db.query(FileActivity).filter_by(event_id=payload.event_id).first() is not None:
        return "already_accepted"
    db.add(
        FileActivity(
            event_id=payload.event_id,
            device_id=payload.device_id,
            device_session_id=payload.device_session_id,
            timestamp=from_ts(payload.timestamp) or datetime.now(timezone.utc),
            operation=payload.operation,
            file_name=payload.file_name,
            file_extension=payload.file_extension,
            directory=payload.directory,
            process_name=getattr(payload, "process_name", None),
            previous_file_name=getattr(payload, "previous_file_name", None),
            previous_directory=getattr(payload, "previous_directory", None),
            subject_username=(str(payload.subject_username).strip()[:120] or None)
            if getattr(payload, "subject_username", None)
            else None,
            source_mechanism=str(getattr(payload, "source_mechanism", "watchdog_rdcw") or "watchdog_rdcw")[:32],
        )
    )
    commit_with_rollback(db)
    return "accepted"


def resolve_device_lab_map(db: Session) -> dict[str, tuple[str | None, str | None]]:
    labs = db.query(Lab).all()
    by_id = {lab.lab_id: lab for lab in labs}
    by_name = {lab.name: lab for lab in labs}
    devices = db.query(Device).filter(Device.device_id != "WEB_DASHBOARD").all()
    result: dict[str, tuple[str | None, str | None]] = {}
    for dev in devices:
        lab = (by_id.get(dev.lab_id) if dev.lab_id else None) or by_id.get(dev.lab_name) or by_name.get(dev.lab_name)
        if lab is not None:
            result[dev.device_id] = (lab.lab_id, lab.name)
        else:
            result[dev.device_id] = (dev.lab_id or dev.lab_name, dev.lab_name or dev.lab_id)
    return result


def record_monitoring_audit_access(
    db: Session,
    session: AdminSession,
    *,
    resource_type: str,
    resource_id: str,
    lab_id: str | None = None,
) -> None:
    resolved_lab_id = None
    if lab_id and db.get(Lab, lab_id) is not None:
        resolved_lab_id = lab_id
    else:
        assigned = (
            db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .first()
        )
        if assigned and db.get(Lab, assigned[0]) is not None:
            resolved_lab_id = assigned[0]
        else:
            first_lab = db.query(Lab.lab_id).first()
            if first_lab is not None:
                resolved_lab_id = first_lab[0]
    if resolved_lab_id is None:
        return
    try:
        db.add(
            AuthorizationAuditEvent(
                event_id=str(uuid4()),
                admin_id=session.admin_id,
                resource_type=resource_type[:50],
                resource_id=resource_id[:100],
                resource_lab_id=resolved_lab_id,
                result="ALLOWED",
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.debug("Skipped monitoring audit event persistence", exc_info=True)


def _apply_scope_filter(
    db: Session,
    session: AdminSession,
    model_cls: Any,
    lab_id: str | None,
    device_id: str | None,
    resource_type: str,
):
    from ..api.auth import require_lab_access

    device_lab_map = resolve_device_lab_map(db)
    allowed_device_ids: set[str] | None = None

    if session.role != "SUPER_ADMIN":
        assigned_lab_ids = {
            row[0]
            for row in db.query(AdminLabAssignment.lab_id)
            .filter_by(admin_id=session.admin_id, active=True)
            .all()
        }
        if not assigned_lab_ids:
            return None, device_lab_map
        allowed_device_ids = {
            dev_id for dev_id, (d_lab_id, _d_lab_name) in device_lab_map.items() if d_lab_id in assigned_lab_ids
        }
        if not allowed_device_ids:
            return None, device_lab_map

    if lab_id is not None:
        lab_row = db.get(Lab, lab_id)
        if lab_row is None:
            raise HTTPException(status_code=404, detail="Laboratory not found")
        require_lab_access(session, lab_id, db, resource_type, "collection")
        lab_devices = {dev_id for dev_id, (d_lab_id, _n) in device_lab_map.items() if d_lab_id == lab_id}
        allowed_device_ids = lab_devices if allowed_device_ids is None else (allowed_device_ids & lab_devices)

    if device_id is not None:
        device = db.get(Device, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        d_lab_id, _ = device_lab_map.get(device_id, (device.lab_id or device.lab_name, device.lab_name))
        if d_lab_id:
            require_lab_access(session, d_lab_id, db, resource_type, device_id)
        if lab_id is not None and d_lab_id != lab_id:
            raise HTTPException(status_code=400, detail="Device does not belong to the requested laboratory")
        allowed_device_ids = {device_id}

    query = db.query(model_cls).join(Device, model_cls.device_id == Device.device_id).filter(Device.device_id != "WEB_DASHBOARD")
    if allowed_device_ids is not None:
        if not allowed_device_ids:
            return None, device_lab_map
        query = query.filter(model_cls.device_id.in_(sorted(allowed_device_ids)))
    return query, device_lab_map


def query_web_activity(
    db: Session,
    session: AdminSession,
    *,
    lab_id: str | None = None,
    device_id: str | None = None,
    student: str | None = None,
    browser: str | None = None,
    domain: str | None = None,
    classification: str | None = None,
    status: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    q: str | None = None,
    include_process_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> WebActivityListResponse:
    norm_start = as_utc(start_time)
    norm_end = as_utc(end_time)
    if norm_start and norm_end and norm_start > norm_end:
        raise HTTPException(status_code=400, detail="start_time must be earlier than or equal to end_time")

    can_view_username = session.role in {"SUPER_ADMIN", "LAB_ADMIN"}
    query, device_lab_map = _apply_scope_filter(db, session, WebActivity, lab_id, device_id, "WEB_ACTIVITY")
    record_monitoring_audit_access(db, session, resource_type="WEB_ACTIVITY", resource_id=device_id or lab_id or "collection", lab_id=lab_id)
    if query is None:
        return WebActivityListResponse(items=[], total=0, limit=limit, offset=offset)

    if not include_process_only:
        query = query.filter(or_(WebActivity.domain.is_not(None), WebActivity.collector != "agent_process"))

    if student and student.strip():
        if not can_view_username:
            return WebActivityListResponse(items=[], total=0, limit=limit, offset=offset)
        term = student.strip()
        query = query.filter(
            or_(
                WebActivity.subject_username.ilike(f"%{term}%"),
                WebActivity.device_session_id.ilike(f"%{term}%"),
            )
        )
    if browser and browser.strip():
        query = query.filter(func.lower(WebActivity.browser) == browser.strip().lower())
    if domain and domain.strip():
        query = query.filter(WebActivity.domain.ilike(f"%{domain.strip()}%"))
    if classification and classification.strip():
        query = query.filter(func.upper(WebActivity.classification) == classification.strip().upper())
    if status and status.strip():
        query = query.filter(func.upper(WebActivity.status) == status.strip().upper())
    if norm_start is not None:
        query = query.filter(WebActivity.timestamp >= norm_start)
    if norm_end is not None:
        query = query.filter(WebActivity.timestamp <= norm_end)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        search_cols = [
            WebActivity.domain.ilike(needle),
            WebActivity.url_path.ilike(needle),
            WebActivity.full_url.ilike(needle),
            WebActivity.page_title.ilike(needle),
            WebActivity.device_id.ilike(needle),
            WebActivity.browser.ilike(needle),
        ]
        if can_view_username:
            search_cols.append(WebActivity.subject_username.ilike(needle))
        query = query.filter(or_(*search_cols))

    total = query.with_entities(func.count(WebActivity.id)).scalar() or 0
    rows = (
        query.order_by(desc(WebActivity.timestamp), desc(WebActivity.id))
        .offset(offset)
        .limit(limit)
        .all()
    )
    items = [
        serialize_web_row(row, device_lab_map=device_lab_map, can_view_username=can_view_username)
        for row in rows
    ]
    return WebActivityListResponse(items=items, total=total, limit=limit, offset=offset)


def serialize_web_row(
    row: WebActivity,
    *,
    device_lab_map: dict[str, tuple[str | None, str | None]],
    can_view_username: bool,
) -> WebActivityItem:
    d_lab_id, d_lab_name = device_lab_map.get(row.device_id, (None, None))
    return WebActivityItem(
        event_id=row.event_id,
        visit_id=row.visit_id,
        device_id=row.device_id,
        lab_id=d_lab_id,
        lab_name=d_lab_name,
        device_session_id=row.device_session_id,
        browser=row.browser,
        domain=row.domain,
        url_path=row.url_path,
        full_url=row.full_url,
        page_title=row.page_title,
        event_type=row.event_type or "PAGE_VISIT",
        visit_started_at=as_utc(row.visit_started_at) or as_utc(row.timestamp),
        last_activity_at=as_utc(row.last_activity_at) or as_utc(row.timestamp),
        ended_at=as_utc(row.ended_at),
        active_duration_seconds=round(float(row.active_duration_seconds or 0.0), 2),
        inactive_duration_seconds=round(float(row.inactive_duration_seconds or 0.0), 2),
        idle_duration_seconds=round(float(row.idle_duration_seconds or 0.0), 2),
        total_duration_seconds=round(float(row.total_duration_seconds or 0.0), 2),
        classification=row.classification or classify_domain(row.domain),
        status=row.status or "RECORDED",
        subject_username=row.subject_username if can_view_username else None,
        tab_id=row.tab_id,
        window_id=row.window_id,
        collector=row.collector or "agent_process",
        timestamp=as_utc(row.timestamp) or datetime.now(timezone.utc),
    )


def query_file_activity(
    db: Session,
    session: AdminSession,
    *,
    lab_id: str | None = None,
    device_id: str | None = None,
    student: str | None = None,
    operation: str | None = None,
    file_extension: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> FileActivityListResponse:
    norm_start = as_utc(start_time)
    norm_end = as_utc(end_time)
    if norm_start and norm_end and norm_start > norm_end:
        raise HTTPException(status_code=400, detail="start_time must be earlier than or equal to end_time")

    can_view_username = session.role in {"SUPER_ADMIN", "LAB_ADMIN"}
    query, device_lab_map = _apply_scope_filter(db, session, FileActivity, lab_id, device_id, "FILE_ACTIVITY")
    record_monitoring_audit_access(db, session, resource_type="FILE_ACTIVITY", resource_id=device_id or lab_id or "collection", lab_id=lab_id)
    if query is None:
        return FileActivityListResponse(items=[], total=0, limit=limit, offset=offset)

    if student and student.strip():
        if not can_view_username:
            return FileActivityListResponse(items=[], total=0, limit=limit, offset=offset)
        term = student.strip()
        query = query.filter(
            or_(
                FileActivity.subject_username.ilike(f"%{term}%"),
                FileActivity.device_session_id.ilike(f"%{term}%"),
            )
        )
    if operation and operation.strip():
        query = query.filter(func.upper(FileActivity.operation) == operation.strip().upper())
    if file_extension and file_extension.strip():
        ext = file_extension.strip().lower()
        if not ext.startswith("."):
            ext = f".{ext}"
        query = query.filter(func.lower(FileActivity.file_extension) == ext)
    if norm_start is not None:
        query = query.filter(FileActivity.timestamp >= norm_start)
    if norm_end is not None:
        query = query.filter(FileActivity.timestamp <= norm_end)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        search_cols = [
            FileActivity.file_name.ilike(needle),
            FileActivity.previous_file_name.ilike(needle),
            FileActivity.file_extension.ilike(needle),
            FileActivity.process_name.ilike(needle),
            FileActivity.device_id.ilike(needle),
        ]
        if can_view_username:
            search_cols.extend([FileActivity.directory.ilike(needle), FileActivity.subject_username.ilike(needle)])
        query = query.filter(or_(*search_cols))

    total = query.with_entities(func.count(FileActivity.id)).scalar() or 0
    rows = (
        query.order_by(desc(FileActivity.timestamp), desc(FileActivity.id))
        .offset(offset)
        .limit(limit)
        .all()
    )
    items = [
        serialize_file_row(row, device_lab_map=device_lab_map, can_view_username=can_view_username)
        for row in rows
    ]
    return FileActivityListResponse(items=items, total=total, limit=limit, offset=offset)


def serialize_file_row(
    row: FileActivity,
    *,
    device_lab_map: dict[str, tuple[str | None, str | None]],
    can_view_username: bool,
) -> FileActivityItem:
    d_lab_id, d_lab_name = device_lab_map.get(row.device_id, (None, None))
    return FileActivityItem(
        event_id=row.event_id,
        device_id=row.device_id,
        lab_id=d_lab_id,
        lab_name=d_lab_name,
        device_session_id=row.device_session_id,
        timestamp=as_utc(row.timestamp) or datetime.now(timezone.utc),
        operation=row.operation,
        file_name=row.file_name,
        file_extension=row.file_extension,
        directory=redact_path_for_role(row.directory, can_view_username) or "",
        process_name=row.process_name,
        previous_file_name=row.previous_file_name,
        previous_directory=redact_path_for_role(row.previous_directory, can_view_username),
        subject_username=row.subject_username if can_view_username else None,
        source_mechanism=row.source_mechanism or "watchdog_rdcw",
    )


def get_policy_disclosure(db: Session, *, lab_id: str | None = None) -> PolicyDisclosureSummary:
    from .security_retention import configured_retention_days

    policy_query = db.query(MonitoringPolicy).filter(MonitoringPolicy.enabled.is_(True))
    if lab_id is not None:
        policy_query = policy_query.filter(or_(MonitoringPolicy.lab_id == lab_id, MonitoringPolicy.lab_id.is_(None)))
    policies = policy_query.order_by(MonitoringPolicy.version.desc()).all()
    active_policy = policies[0] if policies else None
    capture_full = bool(getattr(active_policy, "capture_full_url", True)) if active_policy else True
    excluded: set[str] = set()
    restricted: set[str] = set()
    web_days = 30
    file_days = 30
    for pol in policies:
        excluded |= set(split_csv_list(getattr(pol, "privacy_excluded_domains", "")))
        restricted |= set(split_csv_list(getattr(pol, "restricted_domains", "")))
        if not getattr(pol, "capture_full_url", True):
            capture_full = False
        web_days = max(web_days, int(getattr(pol, "web_retention_days", 30) or 30))
        file_days = max(file_days, int(getattr(pol, "file_retention_days", 30) or 30))

    return PolicyDisclosureSummary(
        monitoring_active=True,
        capture_full_url=capture_full,
        privacy_excluded_domains=sorted(excluded),
        incognito_excluded=True,
        screenshots_disabled=True,
        keylogging_disabled=True,
        retention_days={
            "web": web_days,
            "file": file_days,
            "security": configured_retention_days(),
        },
        restricted_domains_count=len(restricted),
    )


def compute_monitoring_analytics(
    db: Session,
    session: AdminSession,
    *,
    lab_id: str | None = None,
    device_id: str | None = None,
    browser: str | None = None,
    classification: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> MonitoringAnalyticsResponse:
    norm_start = as_utc(start_time)
    norm_end = as_utc(end_time)
    if norm_start and norm_end and norm_start > norm_end:
        raise HTTPException(status_code=400, detail="start_time must be earlier than or equal to end_time")

    web_q, _ = _apply_scope_filter(db, session, WebActivity, lab_id, device_id, "WEB_ACTIVITY")
    file_q, _ = _apply_scope_filter(db, session, FileActivity, lab_id, device_id, "FILE_ACTIVITY")
    record_monitoring_audit_access(db, session, resource_type="MONITORING_ANALYTICS", resource_id=device_id or lab_id or "collection", lab_id=lab_id)

    web_rows: list[WebActivity] = []
    if web_q is not None:
        web_q = web_q.filter(or_(WebActivity.domain.is_not(None), WebActivity.collector != "agent_process"))
        if browser and browser.strip():
            web_q = web_q.filter(func.lower(WebActivity.browser) == browser.strip().lower())
        if classification and classification.strip():
            web_q = web_q.filter(func.upper(WebActivity.classification) == classification.strip().upper())
        if norm_start is not None:
            web_q = web_q.filter(WebActivity.timestamp >= norm_start)
        if norm_end is not None:
            web_q = web_q.filter(WebActivity.timestamp <= norm_end)
        web_rows = web_q.all()

    file_rows: list[FileActivity] = []
    if file_q is not None:
        if norm_start is not None:
            file_q = file_q.filter(FileActivity.timestamp >= norm_start)
        if norm_end is not None:
            file_q = file_q.filter(FileActivity.timestamp <= norm_end)
        file_rows = file_q.all()

    totals = defaultdict(float)
    idle_total = 0.0
    by_domain: dict[str, dict[str, Any]] = {}
    class_counts: Counter[str] = Counter()
    daily_buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"academic": 0.0, "non_academic": 0.0, "other": 0.0, "total_active": 0.0, "visits": 0, "files": 0}
    )
    weekly_buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"academic": 0.0, "non_academic": 0.0, "other": 0.0, "total_active": 0.0, "visits": 0, "files": 0}
    )

    for row in web_rows:
        active_s = float(row.active_duration_seconds or 0.0)
        idle_s = float(row.idle_duration_seconds or 0.0)
        total_s = float(row.total_duration_seconds or 0.0)
        cls_name = row.classification or classify_domain(row.domain)
        totals[cls_name] += active_s
        idle_total += idle_s
        class_counts[cls_name] += 1

        domain_key = (row.domain or "").strip().lower()
        if domain_key:
            agg = by_domain.setdefault(
                domain_key,
                {"domain": domain_key, "visits": 0, "active": 0.0, "total": 0.0, "classification": cls_name},
            )
            agg["visits"] += 1
            agg["active"] += active_s
            agg["total"] += total_s
            if cls_name == "RESTRICTED":
                agg["classification"] = "RESTRICTED"

        ts = as_utc(row.visit_started_at or row.timestamp)
        if ts is not None:
            day_key = ts.date().isoformat()
            iso_year, iso_week, _ = ts.isocalendar()
            week_key = f"{iso_year}-W{iso_week:02d}"
            for bucket in (daily_buckets[day_key], weekly_buckets[week_key]):
                bucket["visits"] += 1
                bucket["total_active"] += active_s
                if cls_name == "ACADEMIC":
                    bucket["academic"] += active_s
                elif cls_name == "NON_ACADEMIC":
                    bucket["non_academic"] += active_s
                else:
                    bucket["other"] += active_s

    op_counts: Counter[str] = Counter()
    ext_counts: Counter[str] = Counter()
    ws_counts: Counter[str] = Counter()
    for frow in file_rows:
        op_counts[frow.operation] += 1
        ext = (frow.file_extension or "").lower() or "(no ext)"
        ext_counts[ext] += 1
        ws_counts[frow.device_id] += 1
        fts = as_utc(frow.timestamp)
        if fts is not None:
            day_key = fts.date().isoformat()
            iso_year, iso_week, _ = fts.isocalendar()
            week_key = f"{iso_year}-W{iso_week:02d}"
            daily_buckets[day_key]["files"] += 1
            weekly_buckets[week_key]["files"] += 1

    domain_rows = [
        DomainAnalyticsRow(
            domain=item["domain"],
            visits=item["visits"],
            active_duration_seconds=round(item["active"], 2),
            total_duration_seconds=round(item["total"], 2),
            classification=item["classification"],
        )
        for item in by_domain.values()
    ]
    most_visited = sorted(domain_rows, key=lambda r: (-r.visits, -r.active_duration_seconds, r.domain))[:10]
    top_by_active = sorted(domain_rows, key=lambda r: (-r.active_duration_seconds, -r.visits, r.domain))[:10]

    breakdown = [
        ClassificationBreakdownRow(
            classification=cls_key,
            visits=class_counts[cls_key],
            active_duration_seconds=round(totals[cls_key], 2),
        )
        for cls_key in ("ACADEMIC", "PRODUCTIVITY", "NEUTRAL", "NON_ACADEMIC", "RESTRICTED")
        if class_counts[cls_key] > 0 or totals[cls_key] > 0
    ]

    total_browsing = round(sum(totals.values()), 2)

    return MonitoringAnalyticsResponse(
        total_browsing_seconds=total_browsing,
        academic_seconds=round(totals["ACADEMIC"], 2),
        productivity_seconds=round(totals["PRODUCTIVITY"], 2),
        non_academic_seconds=round(totals["NON_ACADEMIC"], 2),
        restricted_seconds=round(totals["RESTRICTED"], 2),
        neutral_seconds=round(totals["NEUTRAL"], 2),
        idle_seconds=round(idle_total, 2),
        total_visits=len(web_rows),
        most_visited_websites=most_visited,
        top_websites_by_active_duration=top_by_active,
        classification_breakdown=breakdown,
        file_activity_summary=FileActivitySummary(
            total_events=len(file_rows),
            creates=op_counts["FILE_CREATE"],
            modifies=op_counts["FILE_MODIFY"],
            renames=op_counts["FILE_RENAME"],
            deletes=op_counts["FILE_DELETE"],
            top_extensions=[{"extension": ext, "count": cnt} for ext, cnt in ext_counts.most_common(8)],
            top_workstations=[{"device_id": dev, "count": cnt} for dev, cnt in ws_counts.most_common(8)],
        ),
        daily_trends=[
            TrendBucketRow(
                bucket=key,
                academic_seconds=round(val["academic"], 2),
                non_academic_seconds=round(val["non_academic"], 2),
                other_seconds=round(val["other"], 2),
                total_active_seconds=round(val["total_active"], 2),
                visits=val["visits"],
                file_events=val["files"],
            )
            for key, val in sorted(daily_buckets.items())
        ],
        weekly_trends=[
            TrendBucketRow(
                bucket=key,
                academic_seconds=round(val["academic"], 2),
                non_academic_seconds=round(val["non_academic"], 2),
                other_seconds=round(val["other"], 2),
                total_active_seconds=round(val["total_active"], 2),
                visits=val["visits"],
                file_events=val["files"],
            )
            for key, val in sorted(weekly_buckets.items())
        ],
        policy_disclosure=get_policy_disclosure(db, lab_id=lab_id),
    )
