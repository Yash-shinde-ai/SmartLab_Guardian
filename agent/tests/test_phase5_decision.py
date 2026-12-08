from datetime import datetime, timezone

import pytest

from agent.app.core.decision import Decision, DecisionEngine, ScheduleState, WorkstationContext, WorkstationState
from agent.app.core.workload import WorkloadDetector, WorkloadSignal, WorkloadState
from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig
from pathlib import Path
from agent.app.monitoring.presence import PresenceState
from agent.app.monitoring.presence_simulator import SimulatedPresenceProvider


def context(**changes):
    values = dict(presence=PresenceState.PRESENT, idle_seconds=10, cpu_percent=5, disk_percent=2, workload=WorkloadState.NO_SIGNIFICANT_WORKLOAD, schedule=ScheduleState.ACTIVE_SCHEDULE)
    values.update(changes)
    return WorkstationContext(**values)


def test_simulator_uses_shared_presence_contract():
    simulator = SimulatedPresenceProvider(enabled=True)
    simulator.set_state(PresenceState.PRESENT)
    reading = simulator.read_presence()
    assert reading.state is PresenceState.PRESENT
    assert reading.provider_name == "SIMULATED"
    assert reading.timestamp.tzinfo is not None


def test_disabled_simulator_is_unknown_and_cannot_be_changed():
    simulator = SimulatedPresenceProvider(enabled=False)
    assert simulator.get_state() is PresenceState.UNKNOWN
    with pytest.raises(RuntimeError):
        simulator.set_state(PresenceState.ABSENT)


def test_workload_classification_requires_configured_protected_process():
    detector = WorkloadDetector({"python.exe"})
    assert detector.classify(WorkloadSignal("python.exe", cpu_percent=92, disk_percent=50)) is WorkloadState.BACKGROUND_WORKLOAD
    assert detector.classify(WorkloadSignal("notepad.exe", cpu_percent=92, disk_percent=50)) is WorkloadState.NO_SIGNIFICANT_WORKLOAD
    assert detector.classify(WorkloadSignal("python.exe")) is WorkloadState.UNKNOWN_WORKLOAD


def test_active_present_machine_is_kept_on():
    result = DecisionEngine().evaluate(context())
    assert result.state is WorkstationState.ACTIVE
    assert result.decision is Decision.KEEP_ON


def test_absent_idle_low_resource_after_schedule_is_candidate():
    result = DecisionEngine().evaluate(context(presence=PresenceState.ABSENT, idle_seconds=2400, cpu_percent=2, schedule=ScheduleState.POST_SCHEDULE))
    assert result.state is WorkstationState.LIKELY_UNUSED
    assert result.decision is Decision.SHUTDOWN_CANDIDATE
    assert result.decision_confidence is None


def test_background_protected_work_is_kept_on():
    result = DecisionEngine().evaluate(context(presence=PresenceState.ABSENT, idle_seconds=2400, cpu_percent=94, workload=WorkloadState.BACKGROUND_WORKLOAD, schedule=ScheduleState.POST_SCHEDULE))
    assert result.state is WorkstationState.BACKGROUND_WORK
    assert result.decision is Decision.KEEP_ON


@pytest.mark.parametrize("changes", [
    {"presence": PresenceState.UNKNOWN},
    {"workload": WorkloadState.UNKNOWN_WORKLOAD},
    {"policy_known": False},
    {"schedule": ScheduleState.SCHEDULE_UNKNOWN, "presence": PresenceState.ABSENT, "idle_seconds": 2400, "cpu_percent": 2},
])
def test_uncertainty_is_never_destructive(changes):
    result = DecisionEngine().evaluate(context(**changes))
    assert result.decision is Decision.KEEP_ON


def test_admin_override_has_priority():
    result = DecisionEngine().evaluate(context(presence=PresenceState.ABSENT, idle_seconds=2400, cpu_percent=2, schedule=ScheduleState.POST_SCHEDULE, override="KEEP_ON"))
    assert result.decision is Decision.KEEP_ON
    assert result.reasons == ("ADMIN_OVERRIDE",)


def test_agent_core_owns_provider_and_state_engine():
    config = AgentConfig("PC-01", "PC-01", "PC", "LAB", "http://localhost", 5, 15, 100, "INFO", Path("events"))
    core = AgentCore(config)
    # Without a real sensor, presence is UNKNOWN so it can never authorize a shutdown.
    assert core.presence_provider.read_presence().state is PresenceState.UNKNOWN
    assert core.evaluate_workstation(context()).decision is Decision.KEEP_ON
    core.client.close()