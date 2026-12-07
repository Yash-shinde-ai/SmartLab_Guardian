"""
Workstation Intelligence Service

Implements explainable, safety-first workstation state classification
following the SmartLab Guardian decision architecture.

State vocabulary:
- ACTIVE: Recent user input or verified present user interaction
- IDLE: Inactive user session within normal idle boundaries, no protected work
- BACKGROUND_WORK: Inactive user input combined with an active protected workload
- LIKELY_UNUSED: Multiple independent fresh signals verifying absence and inactivity
- WARNING: A candidate shutdown has entered warning phase (controller-managed)
- SHUTDOWN_PENDING: Shutdown countdown in progress (controller-managed)
- OFFLINE: Workstation has stopped transmitting telemetry / heartbeats
- UNKNOWN: Signals are missing, stale, conflicting, or unverified
"""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..core.database import commit_with_rollback
from ..core.freshness import FUTURE_CLOCK_SKEW_SECONDS, TELEMETRY_FRESH_SECONDS
from ..models.models import (
    ApplicationUsage,
    DecisionEvent,
    Device,
    Lab,
    LabSchedule,
    MonitoringPolicy,
    PCTelemetry,
    WorkstationOverride,
    WorkstationStateHistory,
)

# Standard academic & computational workloads to protect when no policy overrides them
DEFAULT_PROTECTED_WORKLOADS = {
    "python.exe",
    "python3.exe",
    "matlab.exe",
    "blender.exe",
    "render.exe",
    "gcc.exe",
    "g++.exe",
    "cl.exe",
    "javac.exe",
    "code.exe",
    "devenv.exe",
    "jupyter-lab.exe",
    "jupyter-notebook.exe",
}

DEFAULT_ACTIVE_IDLE_SECONDS = 300.0        # 5 minutes
DEFAULT_UNUSED_IDLE_SECONDS = 1800.0       # 30 minutes
DEFAULT_OFFLINE_THRESHOLD_SECONDS = 60.0   # 1 minute without last_seen
DEFAULT_LOW_RESOURCE_PERCENT = 20.0        # < 20% CPU / disk


def _normalize_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_policy_in_window(policy: MonitoringPolicy, now_utc: Optional[datetime] = None) -> bool:
    """Return True when policy effective window includes now_utc."""
    ref_time = _normalize_utc(now_utc) or datetime.now(timezone.utc)
    eff_from = _normalize_utc(policy.effective_from)
    eff_until = _normalize_utc(policy.effective_until)
    if eff_from is not None and eff_from > ref_time:
        return False
    if eff_until is not None and eff_until <= ref_time:
        return False
    return True


def _is_within_time_window(current: time, start: time, end: time) -> bool:
    """Evaluate wall-clock window [start, end], supporting overnight wrap-around."""
    current_naive = current.replace(tzinfo=None)
    start_naive = start.replace(tzinfo=None)
    end_naive = end.replace(tzinfo=None)
    if start_naive <= end_naive:
        return start_naive <= current_naive <= end_naive
    return current_naive >= start_naive or current_naive <= end_naive


def select_active_monitoring_policy(
    db: Session,
    device: Device,
    now_utc: Optional[datetime] = None,
) -> Optional[MonitoringPolicy]:
    """Resolve the authoritative active policy for a device respecting versions and effective windows."""
    ref_time = _normalize_utc(now_utc) or datetime.now(timezone.utc)
    target_lab_id = device.lab_id
    if not target_lab_id and (device.lab_name or "").strip():
        lab_ref = device.lab_name.strip()
        resolved_lab = db.get(Lab, lab_ref) or db.query(Lab).filter_by(name=lab_ref).first()
        target_lab_id = resolved_lab.lab_id if resolved_lab is not None else lab_ref

    query = db.query(MonitoringPolicy)
    if target_lab_id is not None:
        query = query.filter(
            (MonitoringPolicy.lab_id == target_lab_id) | (MonitoringPolicy.lab_id.is_(None))
        )
    else:
        query = query.filter(MonitoringPolicy.lab_id.is_(None))

    in_window = [policy for policy in query.all() if is_policy_in_window(policy, ref_time)]
    if not in_window:
        return None

    # Keep only the highest in-window version per (lab_id, policy_name) lineage
    # so a disabled newer version suppresses fallback to an older enabled revision.
    latest_by_family: dict[tuple[str | None, str], MonitoringPolicy] = {}
    for policy in in_window:
        key = (policy.lab_id, policy.policy_name)
        current = latest_by_family.get(key)
        if current is None or (
            (policy.version, _normalize_utc(policy.effective_from) or ref_time, policy.policy_id)
            > (current.version, _normalize_utc(current.effective_from) or ref_time, current.policy_id)
        ):
            latest_by_family[key] = policy

    enabled_candidates = [policy for policy in latest_by_family.values() if policy.enabled]
    if not enabled_candidates:
        return None

    enabled_candidates.sort(
        key=lambda p: (
            1 if p.lab_id is not None else 0,
            p.version,
            _normalize_utc(p.effective_from) or datetime.fromtimestamp(0, tz=timezone.utc),
            p.policy_id,
        ),
        reverse=True,
    )
    return enabled_candidates[0]


def is_activity_fresh(activity: Optional[WorkstationStateHistory], now_utc: Optional[datetime] = None) -> bool:
    """Return True only when an activity record has is_fresh=True and a fresh timestamp."""
    if activity is None:
        return False
    if getattr(activity, "is_fresh", True) is not True:
        return False
    recorded_at = _normalize_utc(activity.recorded_at)
    if recorded_at is None:
        return False
    ref_time = _normalize_utc(now_utc) or datetime.now(timezone.utc)
    age_seconds = (ref_time - recorded_at).total_seconds()
    return -FUTURE_CLOCK_SKEW_SECONDS <= age_seconds <= TELEMETRY_FRESH_SECONDS


def select_latest_fresh_activity(
    db: Session,
    device_id: str,
    now_utc: Optional[datetime] = None,
) -> Optional[WorkstationStateHistory]:
    """Return the newest verified fresh (is_fresh=True and within freshness window) activity record, or None."""
    ref_time = _normalize_utc(now_utc) or datetime.now(timezone.utc)
    min_ts = ref_time - timedelta(seconds=TELEMETRY_FRESH_SECONDS)
    max_ts = ref_time + timedelta(seconds=FUTURE_CLOCK_SKEW_SECONDS)
    candidates = (
        db.query(WorkstationStateHistory)
        .filter(
            WorkstationStateHistory.device_id == device_id,
            WorkstationStateHistory.is_fresh.is_(True),
            WorkstationStateHistory.recorded_at >= min_ts,
            WorkstationStateHistory.recorded_at <= max_ts,
        )
        .order_by(WorkstationStateHistory.recorded_at.desc(), WorkstationStateHistory.id.desc())
        .limit(20)
        .all()
    )
    for candidate in candidates:
        if is_activity_fresh(candidate, ref_time):
            return candidate
    return None


def get_latest_activity(db: Session, device_id: str) -> Optional[WorkstationStateHistory]:
    """Return the newest non-historical (is_fresh=True) WorkstationStateHistory row for a device."""
    return (
        db.query(WorkstationStateHistory)
        .filter(
            WorkstationStateHistory.device_id == device_id,
            WorkstationStateHistory.is_fresh.is_(True),
        )
        .order_by(WorkstationStateHistory.recorded_at.desc(), WorkstationStateHistory.id.desc())
        .first()
    )


@dataclass(frozen=True)
class WorkstationIntelligence:
    state: str
    decision: str
    reason: str
    explanation: str
    evidence: dict[str, Any] = field(default_factory=dict)
    missing_signals: list[str] = field(default_factory=list)
    confidence: Optional[float] = None
    presence: str = "UNKNOWN"
    workload_status: str = "UNKNOWN"
    protected_workload: Optional[bool] = None
    last_evaluated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    policy_id: Optional[str] = None
    policy_version: Optional[int] = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "decision": self.decision,
            "reason": self.reason,
            "explanation": self.explanation,
            "evidence": self.evidence,
            "missing_signals": self.missing_signals,
            "confidence": self.confidence,
            "presence": self.presence,
            "workload_status": self.workload_status,
            "protected_workload": self.protected_workload,
            "last_evaluated_at": self.last_evaluated_at.isoformat() if self.last_evaluated_at else None,
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
        }


class WorkstationIntelligenceEngine:
    def __init__(
        self,
        active_idle_seconds: float = DEFAULT_ACTIVE_IDLE_SECONDS,
        unused_idle_seconds: float = DEFAULT_UNUSED_IDLE_SECONDS,
        offline_threshold_seconds: float = DEFAULT_OFFLINE_THRESHOLD_SECONDS,
        low_resource_percent: float = DEFAULT_LOW_RESOURCE_PERCENT,
        protected_workloads: Optional[set[str]] = None,
    ):
        self.active_idle_seconds = active_idle_seconds
        self.unused_idle_seconds = unused_idle_seconds
        self.offline_threshold_seconds = offline_threshold_seconds
        self.low_resource_percent = low_resource_percent
        self.protected_workloads = {p.lower() for p in (protected_workloads or DEFAULT_PROTECTED_WORKLOADS)}

    def evaluate(
        self,
        device: Device,
        telemetry: Optional[PCTelemetry] = None,
        activity: Optional[WorkstationStateHistory] = None,
        application: Optional[ApplicationUsage] = None,
        override: Optional[WorkstationOverride] = None,
        policy: Optional[MonitoringPolicy] = None,
        schedule: Optional[LabSchedule] = None,
        presence_state: str = "UNKNOWN",
        now: Optional[datetime] = None,
    ) -> WorkstationIntelligence:
        """
        Evaluate workstation state using the latest authoritative telemetry and activity signals.
        """
        eval_time = now or datetime.now(timezone.utc)
        evidence: dict[str, Any] = {}
        missing_signals: list[str] = []

        # Adopt policy thresholds if configured and currently effective
        eval_utc = _normalize_utc(eval_time) or datetime.now(timezone.utc)
        active_threshold = self.active_idle_seconds
        unused_threshold = self.unused_idle_seconds
        protected_set = self.protected_workloads
        presence_required = True
        allowed_shutdown_start: Optional[time] = None
        allowed_shutdown_end: Optional[time] = None
        minimum_confidence: Optional[float] = None
        policy_id = None
        policy_version = None

        if policy and policy.enabled and is_policy_in_window(policy, eval_utc):
            policy_id = policy.policy_id
            policy_version = policy.version
            presence_required = bool(policy.presence_required)
            minimum_confidence = policy.minimum_confidence
            evidence["policy_name"] = policy.policy_name
            evidence["warning_duration_seconds"] = int(policy.warning_duration_seconds)
            evidence["presence_required"] = presence_required
            if minimum_confidence is not None:
                evidence["minimum_confidence"] = minimum_confidence
            if policy.idle_threshold_seconds > 0:
                unused_threshold = float(policy.idle_threshold_seconds)
                active_threshold = min(active_threshold, unused_threshold / 2.0)
                evidence["idle_threshold_seconds"] = int(unused_threshold)
            if policy.allowed_shutdown_start is not None and policy.allowed_shutdown_end is not None:
                allowed_shutdown_start = policy.allowed_shutdown_start
                allowed_shutdown_end = policy.allowed_shutdown_end
                evidence["allowed_shutdown_window"] = (
                    f"{allowed_shutdown_start.strftime('%H:%M')}-{allowed_shutdown_end.strftime('%H:%M')}"
                )
            if policy.protected_workloads:
                # Comma or whitespace-separated list
                procs = {p.strip().lower() for p in policy.protected_workloads.replace(",", " ").split() if p.strip()}
                if procs:
                    protected_set = procs

        # ----------------------------------------------------------------------
        # 1. OFFLINE Check
        # An offline workstation must NEVER be classified as a shutdown candidate.
        # ----------------------------------------------------------------------
        last_seen = device.last_seen_at
        if last_seen is not None and last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)

        if last_seen is None:
            missing_signals.extend(["last_seen_at", "telemetry", "user_activity"])
            return WorkstationIntelligence(
                state="OFFLINE",
                decision="NO_ACTION",
                reason="OFFLINE_NO_CONTACT",
                explanation="Workstation has never transmitted a heartbeat or telemetry.",
                evidence={"device_id": device.device_id},
                missing_signals=missing_signals,
                presence="UNKNOWN",
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        offline_duration = (eval_time - last_seen).total_seconds()
        if offline_duration > self.offline_threshold_seconds:
            missing_signals.extend(["fresh_telemetry", "user_activity"])
            return WorkstationIntelligence(
                state="OFFLINE",
                decision="NO_ACTION",
                reason="OFFLINE_TIMEOUT",
                explanation=f"Workstation is offline. Last contact was {int(offline_duration)}s ago (threshold: {int(self.offline_threshold_seconds)}s).",
                evidence={"last_seen_at": last_seen.isoformat(), "offline_seconds": round(offline_duration, 1)},
                missing_signals=missing_signals,
                presence="UNKNOWN",
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # ----------------------------------------------------------------------
        # 2. Administrator Override Check
        # ----------------------------------------------------------------------
        if override and override.status == "ACTIVE":
            override_expires = override.expires_at.replace(tzinfo=timezone.utc) if override.expires_at.tzinfo is None else override.expires_at
            if override_expires > eval_time:
                evidence["override_id"] = override.override_id
                evidence["override_reason"] = override.reason
                evidence["override_expires_at"] = override_expires.isoformat()
                return WorkstationIntelligence(
                    state="ACTIVE",
                    decision="KEEP_ON",
                    reason="ADMIN_OVERRIDE",
                    explanation=f"Active administrator override: {override.reason}",
                    evidence=evidence,
                    last_evaluated_at=eval_time,
                    policy_id=policy_id,
                    policy_version=policy_version,
                )

        # ----------------------------------------------------------------------
        # 3. Telemetry Freshness & Resource Evidence
        # ----------------------------------------------------------------------
        telemetry_fresh = False
        if telemetry is not None:
            collected_at = telemetry.collected_at.replace(tzinfo=timezone.utc) if telemetry.collected_at.tzinfo is None else telemetry.collected_at
            telemetry_age = (eval_time - collected_at).total_seconds()
            if telemetry_age <= TELEMETRY_FRESH_SECONDS:
                telemetry_fresh = True
                evidence["cpu_percent"] = telemetry.cpu_percent
                evidence["memory_percent"] = telemetry.memory_percent
                evidence["disk_percent"] = telemetry.disk_percent
                evidence["telemetry_age_seconds"] = round(telemetry_age, 1)
            else:
                missing_signals.append("fresh_telemetry")
                evidence["telemetry_stale_age_seconds"] = round(telemetry_age, 1)
        else:
            missing_signals.append("telemetry")

        # ----------------------------------------------------------------------
        # 4. Active Lab Schedule Check
        # ----------------------------------------------------------------------
        if schedule and schedule.enabled:
            evidence["schedule_name"] = schedule.schedule_name

        # ----------------------------------------------------------------------
        # 5. Presence Evidence
        # LD2410C / ESP32 hardware presence sensor
        # ----------------------------------------------------------------------
        if presence_state == "UNKNOWN":
            missing_signals.append("hardware_presence_sensor")

        # ----------------------------------------------------------------------
        # 6. User Activity Evaluation
        # ----------------------------------------------------------------------
        if activity is None:
            missing_signals.append("user_activity")
            return WorkstationIntelligence(
                state="UNKNOWN",
                decision="KEEP_ON",
                reason="ACTIVITY_MISSING",
                explanation="User activity telemetry has not been reported.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        if getattr(activity, "is_fresh", True) is not True:
            missing_signals.append("fresh_user_activity")
            return WorkstationIntelligence(
                state="UNKNOWN",
                decision="KEEP_ON",
                reason="ACTIVITY_STALE",
                explanation="User activity telemetry is historical/unverified; state cannot be reliably determined.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        activity_recorded = activity.recorded_at.replace(tzinfo=timezone.utc) if activity.recorded_at.tzinfo is None else activity.recorded_at
        activity_age = (eval_time - activity_recorded).total_seconds()
        if activity_age > TELEMETRY_FRESH_SECONDS or activity_age < -FUTURE_CLOCK_SKEW_SECONDS:
            missing_signals.append("fresh_user_activity")
            return WorkstationIntelligence(
                state="UNKNOWN",
                decision="KEEP_ON",
                reason="ACTIVITY_STALE",
                explanation=f"User activity telemetry is stale ({int(activity_age)}s old); state cannot be reliably determined.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        raw_idle_seconds = activity.idle_seconds
        if raw_idle_seconds is None:
            missing_signals.append("idle_seconds")
            return WorkstationIntelligence(
                state="UNKNOWN",
                decision="KEEP_ON",
                reason="IDLE_MEASUREMENT_MISSING",
                explanation="Idle seconds metric is unmeasured or null.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # The authoritative current idle value for shutdown decisions is the latest valid reading reported by the agent.
        # Older historical readings MUST NEVER override a newer input event.
        idle_seconds = max(0.0, raw_idle_seconds)
        evidence["idle_seconds"] = round(idle_seconds, 1)

        # Avoid displaying "0s" when recent activity is detected; format as "0.0s" or fractional/whole seconds
        if idle_seconds < 1.0:
            idle_seconds_display = f"{idle_seconds:.1f}"
        else:
            idle_seconds_display = f"{idle_seconds:.1f}".rstrip("0").rstrip(".")

        # Recent keyboard / mouse input -> ACTIVE
        if idle_seconds < active_threshold:
            return WorkstationIntelligence(
                state="ACTIVE",
                decision="KEEP_ON",
                reason="RECENT_USER_INPUT",
                explanation=f"Active user session: keyboard/mouse interaction within the last {idle_seconds_display}s (threshold: {int(active_threshold)}s).",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="USER_INTERACTIVE",
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # ----------------------------------------------------------------------
        # 7. Inactive User Session: Inspect Workloads
        # ----------------------------------------------------------------------
        # Check active application session for protected computational processes
        active_proc = None
        if application is not None:
            app_started = application.started_at.replace(tzinfo=timezone.utc) if application.started_at.tzinfo is None else application.started_at
            app_age = (eval_time - app_started).total_seconds()
            # If application has not ended, or ended less than 60s ago
            app_still_active = application.ended_at is None
            if not app_still_active and application.ended_at:
                app_ended = application.ended_at.replace(tzinfo=timezone.utc) if application.ended_at.tzinfo is None else application.ended_at
                app_still_active = (eval_time - app_ended).total_seconds() < 60.0

            if app_still_active and application.process_name:
                active_proc = application.process_name.strip()
                evidence["active_process_name"] = active_proc

        is_protected = False
        if active_proc:
            proc_lower = active_proc.lower()
            # Check against configured protected workload set
            is_protected = proc_lower in protected_set or any(proc_lower.endswith(p) for p in protected_set)

        if is_protected:
            # Active protected workload detected
            cpu_val = telemetry.cpu_percent if telemetry_fresh else None
            disk_val = telemetry.disk_percent if telemetry_fresh else None
            significant_resources = (cpu_val is not None and cpu_val >= 10.0) or (disk_val is not None and disk_val >= 10.0)
            
            detail_res = f" (CPU: {cpu_val}%, Disk: {disk_val}%)" if significant_resources else ""
            return WorkstationIntelligence(
                state="BACKGROUND_WORK",
                decision="KEEP_ON",
                reason="PROTECTED_WORKLOAD_ACTIVE",
                explanation=f"User input is idle ({int(idle_seconds)}s), but protected workload '{active_proc}' is active{detail_res}.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="PROTECTED_WORKLOAD",
                protected_workload=True,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # High CPU observed without evidence of a protected process
        # Safety rule: Do not infer a workload is safe to interrupt solely from high CPU,
        # but do not classify as protected unless configured.
        cpu_val = telemetry.cpu_percent if telemetry_fresh else None
        if cpu_val is not None and cpu_val >= 40.0:
            return WorkstationIntelligence(
                state="IDLE",
                decision="KEEP_ON",
                reason="HIGH_CPU_UNCLASSIFIED",
                explanation=f"User is idle ({int(idle_seconds)}s). CPU utilization is high ({cpu_val}%), but no configured protected process was identified. Workstation kept on for safety.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="UNCLASSIFIED_HIGH_CPU",
                protected_workload=False,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # ----------------------------------------------------------------------
        # 8. Idle Session within normal boundaries (< unused_threshold)
        # ----------------------------------------------------------------------
        if idle_seconds < unused_threshold:
            return WorkstationIntelligence(
                state="IDLE",
                decision="KEEP_ON",
                reason="IDLE_SESSION",
                explanation=f"Workstation is idle with no recent user input ({int(idle_seconds)}s, unused threshold: {int(unused_threshold)}s). No active protected workloads.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="NO_SIGNIFICANT_WORKLOAD",
                protected_workload=False,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # ----------------------------------------------------------------------
        # 9. Extended Inactivity (>= unused_threshold)
        # Requirement: LIKELY_UNUSED requires multiple independent fresh signals.
        # A single low CPU reading, high idle duration, or missing presence reading
        # must NEVER be enough to classify a PC as unused.
        # ----------------------------------------------------------------------
        if presence_state == "PRESENT":
            return WorkstationIntelligence(
                state="IDLE",
                decision="KEEP_ON",
                reason="USER_PRESENT",
                explanation=f"Workstation user input is idle ({int(idle_seconds)}s), but physical presence is confirmed.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="NO_SIGNIFICANT_WORKLOAD",
                protected_workload=False,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # If hardware presence is UNKNOWN (sensor unintegrated or unread) and the active policy
        # requires presence verification, fail safe to UNKNOWN / KEEP_ON.
        if presence_required and presence_state == "UNKNOWN":
            return WorkstationIntelligence(
                state="UNKNOWN",
                decision="KEEP_ON",
                reason="PRESENCE_SENSOR_UNVERIFIED",
                explanation=f"Extended idle duration ({int(idle_seconds)}s) observed, but physical presence sensor (LD2410C) is UNKNOWN. Multiple independent signals required to verify unused state.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="NO_SIGNIFICANT_WORKLOAD",
                protected_workload=False,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        if not telemetry_fresh:
            return WorkstationIntelligence(
                state="UNKNOWN",
                decision="KEEP_ON",
                reason="TELEMETRY_INSUFFICIENT",
                explanation="Extended idle observed, but fresh telemetry is missing; cannot verify resource consumption.",
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="NO_SIGNIFICANT_WORKLOAD",
                protected_workload=False,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # Enforce configured shutdown window before marking workstation as SHUTDOWN_CANDIDATE
        if allowed_shutdown_start is not None and allowed_shutdown_end is not None:
            within_window = _is_within_time_window(
                eval_utc.timetz().replace(tzinfo=None),
                allowed_shutdown_start,
                allowed_shutdown_end,
            )
            evidence["within_allowed_shutdown_window"] = within_window
            if not within_window:
                return WorkstationIntelligence(
                    state="IDLE",
                    decision="KEEP_ON",
                    reason="OUTSIDE_SHUTDOWN_WINDOW",
                    explanation=(
                        f"Workstation is idle ({int(idle_seconds)}s), but current UTC time is outside policy shutdown window "
                        f"({allowed_shutdown_start.strftime('%H:%M')}–{allowed_shutdown_end.strftime('%H:%M')})."
                    ),
                    evidence=evidence,
                    missing_signals=missing_signals,
                    presence=presence_state,
                    workload_status="NO_SIGNIFICANT_WORKLOAD",
                    protected_workload=False,
                    last_evaluated_at=eval_time,
                    policy_id=policy_id,
                    policy_version=policy_version,
                )

        # Multi-signal verification: extended idle + fresh low CPU & low disk + absence (when required)
        low_cpu = telemetry.cpu_percent < self.low_resource_percent
        low_disk = telemetry.disk_percent < self.low_resource_percent
        presence_verified = presence_state == "ABSENT" or (not presence_required and presence_state != "PRESENT")

        if presence_verified and low_cpu and low_disk:
            return WorkstationIntelligence(
                state="LIKELY_UNUSED",
                decision="SHUTDOWN_CANDIDATE",
                reason="MULTIPLE_SIGNALS_UNUSED",
                explanation=(
                    f"Verified unused: {'user absent' if presence_state == 'ABSENT' else 'presence check optional by policy'}, "
                    f"idle for {int(idle_seconds)}s, CPU {telemetry.cpu_percent}%, Disk {telemetry.disk_percent}%, no protected workload."
                ),
                evidence=evidence,
                missing_signals=missing_signals,
                presence=presence_state,
                workload_status="NO_SIGNIFICANT_WORKLOAD",
                protected_workload=False,
                last_evaluated_at=eval_time,
                policy_id=policy_id,
                policy_version=policy_version,
            )

        # Insufficient or conflicting evidence
        return WorkstationIntelligence(
            state="UNKNOWN",
            decision="KEEP_ON",
            reason="INSUFFICIENT_EVIDENCE",
            explanation="Workstation signals do not meet all independent criteria for unused state classification.",
            evidence=evidence,
            missing_signals=missing_signals,
            presence=presence_state,
            workload_status="UNKNOWN",
            protected_workload=False,
            last_evaluated_at=eval_time,
            policy_id=policy_id,
            policy_version=policy_version,
        )


def persist_evaluation(
    db: Session,
    device_id: str,
    intelligence: WorkstationIntelligence,
    max_audit_age_seconds: float = 300.0,
) -> Optional[DecisionEvent]:
    """
    Persists evaluation to decision_events table with strict deduplication.
    Avoids writing duplicate records when state, decision, and core reason have not changed.
    """
    latest = (
        db.query(DecisionEvent)
        .filter_by(device_id=device_id)
        .order_by(DecisionEvent.recorded_at.desc())
        .first()
    )

    now = datetime.now(timezone.utc)
    combined_reason = f"{intelligence.reason}: {intelligence.explanation}"[:2000]
    if latest is not None:
        rec_at = latest.recorded_at.replace(tzinfo=timezone.utc) if latest.recorded_at.tzinfo is None else latest.recorded_at
        is_same_state = (latest.state == intelligence.state)
        is_same_decision = (latest.decision == intelligence.decision)
        is_same_reason = (latest.reason == combined_reason or latest.reason.startswith(intelligence.reason))
        is_recent = (now - rec_at).total_seconds() < max_audit_age_seconds

        if is_same_state and is_same_decision and is_same_reason and is_recent:
            # Skip redundant write
            return latest

    event = DecisionEvent(
        event_id=str(uuid4()),
        device_id=device_id,
        state=intelligence.state,
        decision=intelligence.decision,
        reason=combined_reason,
        policy_id=intelligence.policy_id,
        policy_version=intelligence.policy_version,
        recorded_at=now,
    )
    db.add(event)
    commit_with_rollback(db)
    db.refresh(event)
    return event
