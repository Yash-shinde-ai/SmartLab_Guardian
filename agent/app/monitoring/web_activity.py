from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psutil

logger = logging.getLogger("agent.monitoring.web_activity")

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


def domain_matches(hostname: str, patterns: tuple[str, ...] | list[str]) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host:
        return False
    for pattern in patterns:
        candidate = str(pattern or "").strip().lower().lstrip("*.")
        if not candidate:
            continue
        if host == candidate or host.endswith(f".{candidate}"):
            return True
    return False


def sanitize_url_metadata(
    raw_url: str | None,
    *,
    raw_domain: str | None = None,
    raw_url_path: str | None = None,
    raw_title: str | None = None,
    capture_full_url: bool = True,
    privacy_excluded_domains: tuple[str, ...] | list[str] = (),
) -> dict[str, str | None] | None:
    """Normalize and redact URL metadata without capturing credentials or secrets."""
    candidate_url = (raw_url or "").strip()
    if candidate_url:
        try:
            parsed = urlsplit(candidate_url)
        except ValueError:
            return None
        scheme = (parsed.scheme or "").lower()
        if scheme not in {"http", "https"}:
            return None
        hostname = (parsed.hostname or "").lower().rstrip(".")
        if not hostname:
            return None
        excluded = domain_matches(hostname, privacy_excluded_domains)
        if excluded or not capture_full_url:
            return {
                "domain": hostname,
                "url_path": None,
                "full_url": None,
                "page_title": None if excluded else (_clean_title(raw_title)),
            }
        clean_params = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.strip().lower() not in SENSITIVE_QUERY_KEYS
        ]
        clean_query = urlencode(clean_params)
        clean_path = parsed.path or "/"
        url_path = f"{clean_path}?{clean_query}" if clean_query else clean_path
        netloc = hostname if parsed.port is None else f"{hostname}:{parsed.port}"
        safe_full = urlunsplit((scheme, netloc, clean_path, clean_query, ""))
        return {
            "domain": hostname,
            "url_path": url_path[:1024],
            "full_url": safe_full[:2048],
            "page_title": _clean_title(raw_title),
        }

    domain = (raw_domain or "").strip().lower().rstrip(".")
    if not domain:
        return None
    excluded = domain_matches(domain, privacy_excluded_domains)
    if excluded or not capture_full_url:
        return {
            "domain": domain,
            "url_path": None,
            "full_url": None,
            "page_title": None if excluded else _clean_title(raw_title),
        }
    clean_path = (raw_url_path or "").strip() or "/"
    if "?" in clean_path:
        path_part, query_part = clean_path.split("?", 1)
        clean_params = [
            (k, v)
            for k, v in parse_qsl(query_part, keep_blank_values=False)
            if k.strip().lower() not in SENSITIVE_QUERY_KEYS
        ]
        clean_query = urlencode(clean_params)
        clean_path = f"{path_part or '/'}?{clean_query}" if clean_query else (path_part or "/")
    return {
        "domain": domain,
        "url_path": clean_path[:1024],
        "full_url": f"https://{domain}{clean_path}"[:2048] if clean_path.startswith("/") else None,
        "page_title": _clean_title(raw_title),
    }


def _clean_title(raw_title: str | None) -> str | None:
    if not isinstance(raw_title, str):
        return None
    cleaned = " ".join(raw_title.split()).strip()
    return cleaned[:512] if cleaned else None


@dataclass(frozen=True)
class WebActivityEvent:
    event_id: str
    device_id: str
    device_session_id: str
    browser: str
    domain: str | None
    url_path: str | None
    timestamp: float

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ExtensionVisitEvent:
    event_id: str
    visit_id: str
    device_id: str
    device_session_id: str
    browser: str
    domain: str
    url_path: str | None
    full_url: str | None
    page_title: str | None
    event_type: str
    status: str
    visit_started_at: float
    last_activity_at: float
    ended_at: float | None
    active_duration_seconds: float
    inactive_duration_seconds: float
    idle_duration_seconds: float
    total_duration_seconds: float
    classification: str | None
    subject_username: str | None
    tab_id: int | None
    window_id: int | None
    timestamp: float
    collector: str = "browser_extension"

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class BrowserActivityAdapter:
    browser_processes = {
        "chrome.exe": "Chrome",
        "msedge.exe": "Edge",
        "firefox.exe": "Firefox",
    }

    def active_browser(self) -> str | None:
        try:
            names = {process.info["name"].lower() for process in psutil.process_iter(["name"]) if process.info["name"]}
        except psutil.Error:
            return None
        return next((browser for process, browser in self.browser_processes.items() if process in names), None)

    def collect(self, device_id: str, device_session_id: str, now: float | None = None) -> WebActivityEvent | None:
        browser = self.active_browser()
        if browser is None:
            return None
        # Safe Windows browser metadata does not expose a reliable URL without browser extension APIs.
        return WebActivityEvent(str(uuid4()), device_id, device_session_id, browser, None, None, now or time.time())


class WebActivityMonitor:
    def __init__(self, enabled: bool, adapter: BrowserActivityAdapter | None = None) -> None:
        self.enabled = enabled
        self.adapter = adapter or BrowserActivityAdapter()
        self._last_browser: str | None = None

    def collect(self, device_id: str, device_session_id: str) -> WebActivityEvent | None:
        if not self.enabled:
            return None
        event = self.adapter.collect(device_id, device_session_id)
        if event is None:
            self._last_browser = None
            return None
        if event.browser == self._last_browser:
            return None
        self._last_browser = event.browser
        return event


class BrowserSessionReconciler:
    """Reconciles extension visit lifecycles, clamps durations against OS idle/lock, and recovers interrupted sessions."""

    _terminal_statuses = frozenset({"COMPLETED", "BLOCKED", "INTERRUPTED"})

    def __init__(
        self,
        *,
        device_id: str,
        state_path: str | Path,
        emit_event: Callable[[dict[str, Any]], None],
        get_session_id: Callable[[], str],
        get_username: Callable[[], str | None] = lambda: None,
        get_idle_seconds: Callable[[], float | None] = lambda: None,
        is_locked: Callable[[], bool] = lambda: False,
        get_policy: Callable[[], dict[str, Any]] = lambda: {},
    ) -> None:
        self.device_id = device_id
        self.state_path = Path(state_path)
        self.emit_event = emit_event
        self.get_session_id = get_session_id
        self.get_username = get_username
        self.get_idle_seconds = get_idle_seconds
        self.is_locked = is_locked
        self.get_policy = get_policy
        self._lock = threading.RLock()
        self._active_visits: dict[str, dict[str, Any]] = self._load_state()
        self._seen_event_ids: set[str] = set()
        self._last_extension_event_at: float = 0.0

    @property
    def active_visit_count(self) -> int:
        with self._lock:
            return len(self._active_visits)

    @property
    def last_extension_event_at(self) -> float:
        with self._lock:
            return self._last_extension_event_at

    def has_recent_extension_activity(self, within_seconds: float = 120.0, now: float | None = None) -> bool:
        current = now if now is not None else time.time()
        with self._lock:
            return self._last_extension_event_at > 0 and (current - self._last_extension_event_at) <= within_seconds

    def _load_state(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        visits: dict[str, dict[str, Any]] = {}
        for visit_id, item in raw.items():
            if isinstance(visit_id, str) and isinstance(item, dict):
                visits[visit_id] = dict(item)
        return visits

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        if not self._active_visits:
            if self.state_path.exists():
                self.state_path.unlink(missing_ok=True)
            return
        tmp_path = self.state_path.with_name(f"{self.state_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp_path.write_text(json.dumps(self._active_visits, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp_path, self.state_path)

    def reconcile_interrupted(self, reason: str = "VISIT_INTERRUPTED", now: float | None = None) -> int:
        """Close any active visits persisted before a restart or crash without inflating active duration."""
        current_ts = float(now if now is not None else time.time())
        events_to_emit: list[ExtensionVisitEvent] = []
        with self._lock:
            if not self._active_visits:
                return 0
            for visit_id, state in list(self._active_visits.items()):
                domain = str(state.get("domain") or "").strip()
                if not domain:
                    continue
                started_at = float(state.get("visit_started_at") or current_ts)
                last_seen = float(state.get("last_activity_at") or state.get("timestamp") or started_at)
                ended_at = max(started_at, min(current_ts, last_seen))
                active_s = max(0.0, float(state.get("active_duration_seconds") or 0.0))
                inactive_s = max(0.0, float(state.get("inactive_duration_seconds") or 0.0))
                idle_s = max(0.0, float(state.get("idle_duration_seconds") or 0.0))
                total_s = round(max(active_s + inactive_s + idle_s, max(0.0, ended_at - started_at)), 2)
                events_to_emit.append(
                    ExtensionVisitEvent(
                        event_id=str(uuid4()),
                        visit_id=visit_id,
                        device_id=self.device_id,
                        device_session_id=str(state.get("device_session_id") or self.get_session_id()),
                        browser=str(state.get("browser") or "Chrome"),
                        domain=domain,
                        url_path=state.get("url_path"),
                        full_url=state.get("full_url"),
                        page_title=state.get("page_title"),
                        event_type=reason,
                        status="INTERRUPTED",
                        visit_started_at=started_at,
                        last_activity_at=last_seen,
                        ended_at=ended_at,
                        active_duration_seconds=round(active_s, 2),
                        inactive_duration_seconds=round(inactive_s, 2),
                        idle_duration_seconds=round(idle_s, 2),
                        total_duration_seconds=total_s,
                        classification=state.get("classification"),
                        subject_username=state.get("subject_username"),
                        tab_id=state.get("tab_id"),
                        window_id=state.get("window_id"),
                        timestamp=ended_at,
                        collector=str(state.get("collector") or "browser_extension"),
                    )
                )
            self._active_visits.clear()
            self._save_state()

        for event in events_to_emit:
            self.emit_event(event.as_dict())
        return len(events_to_emit)

    def close_all_active(self, now: float | None = None) -> int:
        return self.reconcile_interrupted(reason="SESSION_FINALIZED", now=now)

    def ingest_extension_event(self, payload: dict[str, Any], now: float | None = None) -> ExtensionVisitEvent | None:
        if not isinstance(payload, dict):
            raise ValueError("Payload must be a JSON object")

        event_id = str(payload.get("event_id") or uuid4()).strip() or str(uuid4())
        policy = self.get_policy() or {}
        capture_full_url = policy.get("capture_full_url", True) is not False
        privacy_excluded = policy.get("privacy_excluded_domains") or ()
        restricted_domains = policy.get("restricted_domains") or ()

        sanitized = sanitize_url_metadata(
            payload.get("full_url") or payload.get("url"),
            raw_domain=payload.get("domain"),
            raw_url_path=payload.get("url_path"),
            raw_title=payload.get("page_title"),
            capture_full_url=capture_full_url,
            privacy_excluded_domains=privacy_excluded,
        )
        if sanitized is None:
            return None

        visit_id = str(payload.get("visit_id") or payload.get("event_id") or uuid4()).strip()[:64]
        if not visit_id:
            return None

        event_ts = _coerce_ts(payload.get("timestamp"), fallback=float(now if now is not None else time.time()))
        started_at = _coerce_ts(payload.get("visit_started_at"), fallback=event_ts)
        if started_at > event_ts:
            started_at = event_ts

        raw_status = str(payload.get("status") or "ACTIVE").strip().upper()
        if raw_status not in {"ACTIVE", "PAUSED", "IDLE", "COMPLETED", "BLOCKED", "INTERRUPTED"}:
            raw_status = "ACTIVE"
        raw_event_type = str(payload.get("event_type") or "PAGE_VISIT").strip().upper()[:48]
        browser = str(payload.get("browser") or "Chrome").strip()[:40] or "Chrome"

        with self._lock:
            if event_id in self._seen_event_ids:
                return None
            if len(self._seen_event_ids) > 4096:
                self._seen_event_ids.clear()
            self._seen_event_ids.add(event_id)

            prev = self._active_visits.get(visit_id)
            prev_active = float(prev.get("active_duration_seconds") or 0.0) if prev else 0.0
            prev_inactive = float(prev.get("inactive_duration_seconds") or 0.0) if prev else 0.0
            prev_idle = float(prev.get("idle_duration_seconds") or 0.0) if prev else 0.0
            prev_started = float(prev.get("visit_started_at") or started_at) if prev else started_at
            started_at = min(started_at, prev_started)
            last_act = _coerce_ts(payload.get("last_activity_at"), fallback=event_ts)
            if prev and prev.get("last_activity_at"):
                last_act = max(last_act, float(prev["last_activity_at"]))

            active_s = max(prev_active, _non_neg_float(payload.get("active_duration_seconds")))
            inactive_s = max(prev_inactive, _non_neg_float(payload.get("inactive_duration_seconds")))
            idle_s = max(prev_idle, _non_neg_float(payload.get("idle_duration_seconds")))

            # Cross-check active delta against OS idle / lock state so browser focus doesn't count away-from-keyboard time.
            added_active = max(0.0, active_s - prev_active)
            os_idle = self.get_idle_seconds()
            os_locked = bool(self.is_locked())
            if added_active > 0 and (os_locked or (os_idle is not None and os_idle >= 60.0)):
                reclassify = added_active if os_locked else min(added_active, os_idle or added_active)
                active_s = max(prev_active, round(active_s - reclassify, 2))
                idle_s = round(idle_s + reclassify, 2)

            max_span = max(0.0, event_ts - started_at) + 1.0
            if active_s + inactive_s + idle_s > max_span:
                overflow = (active_s + inactive_s + idle_s) - max_span
                if active_s - prev_active >= overflow:
                    active_s -= overflow
                else:
                    active_s = min(active_s, max_span)
            total_s = round(max(active_s + inactive_s + idle_s, 0.0), 2)

            ended_at = _optional_ts(payload.get("ended_at"))
            if raw_status in self._terminal_statuses and ended_at is None:
                ended_at = event_ts

            subject_user = (
                str(payload.get("subject_username")).strip()[:120]
                if payload.get("subject_username")
                else self.get_username()
            )
            device_session_id = str((prev or {}).get("device_session_id") or self.get_session_id())
            classification = "RESTRICTED" if domain_matches(sanitized["domain"] or "", restricted_domains) else None
            if raw_status == "BLOCKED":
                classification = "RESTRICTED"

            tab_id = payload.get("tab_id") if isinstance(payload.get("tab_id"), int) else None
            window_id = payload.get("window_id") if isinstance(payload.get("window_id"), int) else None

            event = ExtensionVisitEvent(
                event_id=event_id,
                visit_id=visit_id,
                device_id=self.device_id,
                device_session_id=device_session_id,
                browser=browser,
                domain=sanitized["domain"] or "",
                url_path=sanitized["url_path"],
                full_url=sanitized["full_url"],
                page_title=sanitized["page_title"],
                event_type=raw_event_type,
                status=raw_status,
                visit_started_at=started_at,
                last_activity_at=last_act,
                ended_at=ended_at,
                active_duration_seconds=round(active_s, 2),
                inactive_duration_seconds=round(inactive_s, 2),
                idle_duration_seconds=round(idle_s, 2),
                total_duration_seconds=total_s,
                classification=classification,
                subject_username=subject_user,
                tab_id=tab_id,
                window_id=window_id,
                timestamp=event_ts,
                collector=str(payload.get("collector") or "browser_extension")[:32],
            )
            self._last_extension_event_at = time.time()
            if raw_status in self._terminal_statuses:
                self._active_visits.pop(visit_id, None)
            else:
                self._active_visits[visit_id] = event.as_dict()
            self._save_state()

        self.emit_event(event.as_dict())
        return event


def _coerce_ts(value: Any, *, fallback: float) -> float:
    try:
        numeric = float(value)
        if numeric > 1e12:
            numeric /= 1000.0
        return numeric if numeric > 0 else fallback
    except (TypeError, ValueError):
        return fallback


def _optional_ts(value: Any) -> float | None:
    if value is None:
        return None
    try:
        numeric = float(value)
        if numeric > 1e12:
            numeric /= 1000.0
        return numeric if numeric > 0 else None
    except (TypeError, ValueError):
        return None


def _non_neg_float(value: Any) -> float:
    try:
        numeric = float(value or 0.0)
        return max(0.0, numeric)
    except (TypeError, ValueError):
        return 0.0
