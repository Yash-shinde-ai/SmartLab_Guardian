from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum

from .workload import WorkloadState
from ..monitoring.presence import PresenceState


class WorkstationState(StrEnum):
    ACTIVE = "ACTIVE"
    IDLE = "IDLE"
    BACKGROUND_WORK = "BACKGROUND_WORK"
    LIKELY_UNUSED = "LIKELY_UNUSED"
    UNKNOWN = "UNKNOWN"
    WARNING = "WARNING"
    SHUTDOWN_PENDING = "SHUTDOWN_PENDING"
    OFFLINE = "OFFLINE"


class Decision(StrEnum):
    KEEP_ON = "KEEP_ON"
    SHUTDOWN_CANDIDATE = "SHUTDOWN_CANDIDATE"
    NO_ACTION = "NO_ACTION"
    UNKNOWN = "UNKNOWN"


class ScheduleState(StrEnum):
    ACTIVE_SCHEDULE = "ACTIVE_SCHEDULE"
    POST_SCHEDULE = "POST_SCHEDULE"
    NO_SCHEDULE = "NO_SCHEDULE"
    SCHEDULE_UNKNOWN = "SCHEDULE_UNKNOWN"


@dataclass(frozen=True)
class WorkstationContext:
    presence: PresenceState
    idle_seconds: float | None
    cpu_percent: float | None
    memory_percent: float | None = None
    disk_percent: float | None = None
    workload: WorkloadState = WorkloadState.UNKNOWN_WORKLOAD
    schedule: ScheduleState = ScheduleState.SCHEDULE_UNKNOWN
    policy_known: bool = True
    override: str | None = None
    policy_id: str | None = None
    policy_version: int | None = None
    online: bool = True
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    presence_provider: str = "unknown"


@dataclass(frozen=True)
class DecisionResult:
    state: WorkstationState
    decision: Decision
    decision_confidence: None = None
    reasons: tuple[str, ...] = ()
    signals: dict[str, object] = field(default_factory=dict)
    policy_id: str | None = None
    policy_version: int | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, object]:
        return {
            "state": self.state.value if hasattr(self.state, "value") else str(self.state),
            "decision": self.decision.value if hasattr(self.decision, "value") else str(self.decision),
            "reasons": list(self.reasons),
            "signals": self.signals,
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "recorded_at": self.timestamp.isoformat() if self.timestamp else None,
        }


class DecisionEngine:
    def __init__(self, idle_threshold_seconds: float = 1800.0, low_resource_percent: float = 20.0) -> None:
        self.idle_threshold_seconds = idle_threshold_seconds
        self.low_resource_percent = low_resource_percent

    def evaluate(self, context: WorkstationContext) -> DecisionResult:
        reasons: list[str] = []
        if not context.online:
            return self._result(context, WorkstationState.OFFLINE, Decision.KEEP_ON, ("CONTROL_UNAVAILABLE",))
        if context.override == "KEEP_ON":
            return self._result(context, WorkstationState.ACTIVE, Decision.KEEP_ON, ("ADMIN_OVERRIDE",))
        if not context.policy_known:
            return self._result(context, WorkstationState.UNKNOWN, Decision.KEEP_ON, ("POLICY_UNKNOWN",))
        if context.workload == WorkloadState.UNKNOWN_WORKLOAD:
            return self._result(context, WorkstationState.UNKNOWN, Decision.KEEP_ON, ("WORKLOAD_UNKNOWN",))
        if context.workload in {WorkloadState.ACTIVE_WORKLOAD, WorkloadState.BACKGROUND_WORKLOAD}:
            state = WorkstationState.BACKGROUND_WORK if context.workload == WorkloadState.BACKGROUND_WORKLOAD else WorkstationState.ACTIVE
            return self._result(context, state, Decision.KEEP_ON, ("PROTECTED_WORKLOAD",))
        if context.schedule == ScheduleState.ACTIVE_SCHEDULE:
            return self._result(context, WorkstationState.ACTIVE, Decision.KEEP_ON, ("ACTIVE_LAB_SCHEDULE",))
        if context.presence == PresenceState.UNKNOWN:
            return self._result(context, WorkstationState.UNKNOWN, Decision.KEEP_ON, ("PRESENCE_UNKNOWN",))
        if context.presence == PresenceState.PRESENT:
            if context.idle_seconds is not None and context.idle_seconds >= self.idle_threshold_seconds:
                return self._result(context, WorkstationState.IDLE, Decision.KEEP_ON, ("PRESENT", "IDLE"))
            return self._result(context, WorkstationState.ACTIVE, Decision.KEEP_ON, ("PRESENT", "RECENT_ACTIVITY"))
        if context.idle_seconds is None:
            return self._result(context, WorkstationState.UNKNOWN, Decision.KEEP_ON, ("IDLE_DURATION_UNKNOWN",))
        if context.idle_seconds < self.idle_threshold_seconds:
            return self._result(context, WorkstationState.IDLE, Decision.KEEP_ON, ("ABSENT", "RECENT_ACTIVITY"))
        if context.schedule == ScheduleState.SCHEDULE_UNKNOWN:
            return self._result(context, WorkstationState.UNKNOWN, Decision.KEEP_ON, ("SCHEDULE_UNKNOWN",))
        if context.schedule in {ScheduleState.NO_SCHEDULE, ScheduleState.POST_SCHEDULE}:
            low_cpu = context.cpu_percent is not None and context.cpu_percent < self.low_resource_percent
            if low_cpu:
                reasons.extend(("ABSENT", "LONG_IDLE", "LOW_RESOURCE", context.schedule.value))
                return self._result(context, WorkstationState.LIKELY_UNUSED, Decision.SHUTDOWN_CANDIDATE, tuple(reasons))
        return self._result(context, WorkstationState.UNKNOWN, Decision.KEEP_ON, ("INSUFFICIENT_EVIDENCE",))

    def _result(self, context: WorkstationContext, state: WorkstationState, decision: Decision, reasons: tuple[str, ...]) -> DecisionResult:
        signals = {
            "presence": context.presence.value if hasattr(context.presence, "value") else str(context.presence),
            "presence_provider": getattr(context, "presence_provider", "unknown"),
            "idle_seconds": context.idle_seconds,
            "cpu_percent": context.cpu_percent,
            "workload": context.workload.value if hasattr(context.workload, "value") else str(context.workload),
            "schedule": context.schedule.value if hasattr(context.schedule, "value") else str(context.schedule),
            "override": context.override,
        }
        return DecisionResult(
            state=state,
            decision=decision,
            reasons=reasons,
            signals=signals,
            policy_id=context.policy_id,
            policy_version=context.policy_version,
            timestamp=context.timestamp,
        )
