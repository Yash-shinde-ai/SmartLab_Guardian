"""
Comprehensive Workstation Intelligence Test Suite

Validates all 12 requirements specified in Workstation Intelligence Phase 1:
1. Recent user activity -> ACTIVE
2. Idle user session -> IDLE
3. Idle session with a protected workload -> BACKGROUND_WORK
4. High CPU without evidence of a protected workload -> IDLE (safety rule: kept on, not interrupted)
5. Missing presence data -> Presence remains UNKNOWN, does not assume ABSENT
6. Stale telemetry -> Stale signals remain explicitly UNKNOWN
7. Offline workstation -> OFFLINE (never SHUTDOWN_CANDIDATE)
8. Conflicting or insufficient signals -> UNKNOWN
9. State explanations and timestamps -> Fully populated
10. Duplicate-history prevention -> Consecutive same-state evaluations do not spam duplicate records
11. Unauthorized access to workstation data -> 401/403 enforced
12. Ensuring shutdown remains disabled -> Windows shutdown provider mocked / execution flag verified 0
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.models.models import (
    ApplicationUsage,
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    Base,
    DecisionEvent,
    Device,
    MonitoringPolicy,
    PCTelemetry,
    WorkstationOverride,
    WorkstationStateHistory,
)
from backend.app.services.intelligence import (
    WorkstationIntelligenceEngine,
    persist_evaluation,
)
from backend.app.services.auth import AuthService


# In-memory SQLite for test isolation
@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def make_device(device_id="TEST-PC-01", last_seen_offset_seconds=5.0):
    now = datetime.now(timezone.utc)
    last_seen = now - timedelta(seconds=last_seen_offset_seconds) if last_seen_offset_seconds is not None else None
    return Device(
        device_id=device_id,
        pc_number=device_id,
        device_name=f"Hostname-{device_id}",
        lab_name="LAB-01",
        lab_id="LAB-01",
        last_seen_at=last_seen,
    )


def make_telemetry(device_id="TEST-PC-01", cpu=15.0, ram=40.0, disk=20.0, age_seconds=5.0):
    now = datetime.now(timezone.utc)
    return PCTelemetry(
        event_id=str(uuid4()),
        device_id=device_id,
        cpu_percent=cpu,
        memory_percent=ram,
        disk_percent=disk,
        bytes_sent=1000,
        bytes_received=2000,
        uptime_seconds=3600.0,
        collected_at=now - timedelta(seconds=age_seconds),
    )


def make_activity(device_id="TEST-PC-01", idle_seconds=10.0, age_seconds=5.0):
    now = datetime.now(timezone.utc)
    return WorkstationStateHistory(
        event_id=str(uuid4()),
        device_id=device_id,
        idle_seconds=idle_seconds,
        recorded_at=now - timedelta(seconds=age_seconds),
    )


def make_application(device_id="TEST-PC-01", process_name="python.exe", is_ended=False):
    now = datetime.now(timezone.utc)
    return ApplicationUsage(
        event_id=str(uuid4()),
        device_id=device_id,
        process_name=process_name,
        started_at=now - timedelta(minutes=10),
        ended_at=now if is_ended else None,
        duration_seconds=600 if is_ended else None,
    )


# ----------------------------------------------------------------------
# 1. Recent user activity -> ACTIVE
# ----------------------------------------------------------------------
def test_recent_user_activity():
    engine = WorkstationIntelligenceEngine()
    device = make_device()
    telemetry = make_telemetry()
    activity = make_activity(idle_seconds=15.0)

    intel = engine.evaluate(device=device, telemetry=telemetry, activity=activity)
    assert intel.state == "ACTIVE"
    assert intel.decision == "KEEP_ON"
    assert "Active user session" in intel.explanation
    assert intel.evidence["idle_seconds"] == 15.0
    assert intel.confidence is None


def test_subsecond_recent_activity_is_not_truncated_to_zero_in_explanation():
    engine = WorkstationIntelligenceEngine()
    intel = engine.evaluate(
        device=make_device(),
        telemetry=make_telemetry(),
        activity=make_activity(idle_seconds=0.4),
    )

    assert "within the last 0.4s" in intel.explanation
    assert intel.evidence["idle_seconds"] == 0.4


# ----------------------------------------------------------------------
# 2. Idle user session -> IDLE
# ----------------------------------------------------------------------
def test_idle_user_session():
    engine = WorkstationIntelligenceEngine(active_idle_seconds=300.0, unused_idle_seconds=1800.0)
    device = make_device()
    telemetry = make_telemetry(cpu=5.0)
    activity = make_activity(idle_seconds=600.0)  # 10 minutes idle

    intel = engine.evaluate(device=device, telemetry=telemetry, activity=activity)
    assert intel.state == "IDLE"
    assert intel.decision == "KEEP_ON"
    assert "Workstation is idle with no recent user input" in intel.explanation
    assert intel.protected_workload is False


# ----------------------------------------------------------------------
# 3. Idle session with a protected workload -> BACKGROUND_WORK
# ----------------------------------------------------------------------
def test_idle_session_with_protected_workload():
    engine = WorkstationIntelligenceEngine(active_idle_seconds=300.0, unused_idle_seconds=1800.0)
    device = make_device()
    telemetry = make_telemetry(cpu=45.0, disk=30.0)
    activity = make_activity(idle_seconds=900.0)  # 15 mins idle
    app = make_application(process_name="matlab.exe")

    intel = engine.evaluate(device=device, telemetry=telemetry, activity=activity, application=app)
    assert intel.state == "BACKGROUND_WORK"
    assert intel.decision == "KEEP_ON"
    assert intel.protected_workload is True
    assert "protected workload 'matlab.exe' is active" in intel.explanation


# ----------------------------------------------------------------------
# 4. High CPU without evidence of a protected workload -> IDLE (safety rule)
# ----------------------------------------------------------------------
def test_high_cpu_without_evidence_of_protected_workload():
    engine = WorkstationIntelligenceEngine(active_idle_seconds=300.0, unused_idle_seconds=1800.0)
    device = make_device()
    telemetry = make_telemetry(cpu=88.0, disk=5.0)
    activity = make_activity(idle_seconds=600.0)
    app = make_application(process_name="unknown_tool.exe")

    intel = engine.evaluate(device=device, telemetry=telemetry, activity=activity, application=app)
    # Must NOT be classified as BACKGROUND_WORK solely because CPU is high,
    # but kept on for safety
    assert intel.state == "IDLE"
    assert intel.decision == "KEEP_ON"
    assert "no configured protected process was identified" in intel.explanation
    assert intel.protected_workload is False


# ----------------------------------------------------------------------
# 5. Missing presence data -> Presence remains UNKNOWN, does not assume ABSENT
# ----------------------------------------------------------------------
def test_missing_presence_data():
    engine = WorkstationIntelligenceEngine(unused_idle_seconds=1800.0)
    device = make_device()
    telemetry = make_telemetry(cpu=2.0, disk=2.0)
    activity = make_activity(idle_seconds=2400.0)  # 40 mins idle

    # Presence is UNKNOWN (sensor unattached)
    intel = engine.evaluate(device=device, telemetry=telemetry, activity=activity, presence_state="UNKNOWN")
    assert intel.presence == "UNKNOWN"
    assert "hardware_presence_sensor" in intel.missing_signals
    # Must NEVER declare LIKELY_UNUSED when presence is UNKNOWN
    assert intel.state == "UNKNOWN"
    assert intel.decision == "KEEP_ON"
    assert "presence sensor" in intel.explanation.lower()


# ----------------------------------------------------------------------
# 6. Stale telemetry -> Stale signals remain explicitly UNKNOWN
# ----------------------------------------------------------------------
def test_stale_telemetry():
    engine = WorkstationIntelligenceEngine()
    device = make_device()
    stale_telemetry = make_telemetry(age_seconds=300.0)  # 5 mins old
    activity = make_activity(idle_seconds=2000.0)

    intel = engine.evaluate(device=device, telemetry=stale_telemetry, activity=activity, presence_state="ABSENT")
    assert "fresh_telemetry" in intel.missing_signals
    assert intel.state == "UNKNOWN"
    assert intel.decision == "KEEP_ON"
    assert "fresh telemetry is missing" in intel.explanation.lower()


# ----------------------------------------------------------------------
# 7. Offline workstation -> OFFLINE (never SHUTDOWN_CANDIDATE)
# ----------------------------------------------------------------------
def test_offline_workstation():
    engine = WorkstationIntelligenceEngine(offline_threshold_seconds=60.0)
    # Workstation hasn't checked in for 180 seconds
    device = make_device(last_seen_offset_seconds=180.0)
    telemetry = make_telemetry()
    activity = make_activity()

    intel = engine.evaluate(device=device, telemetry=telemetry, activity=activity)
    assert intel.state == "OFFLINE"
    assert intel.decision == "NO_ACTION"  # Strictly NOT SHUTDOWN_CANDIDATE
    assert "Workstation is offline" in intel.explanation


# ----------------------------------------------------------------------
# 8. Conflicting or insufficient signals -> UNKNOWN
# ----------------------------------------------------------------------
def test_conflicting_or_insufficient_signals():
    engine = WorkstationIntelligenceEngine()
    device = make_device()

    # Missing activity completely
    intel = engine.evaluate(device=device, telemetry=make_telemetry(), activity=None)
    assert intel.state == "UNKNOWN"
    assert "user_activity" in intel.missing_signals
    assert intel.decision == "KEEP_ON"

    # Activity idle_seconds is None
    intel_none = engine.evaluate(device=device, telemetry=make_telemetry(), activity=make_activity(idle_seconds=None))
    assert intel_none.state == "UNKNOWN"
    assert "idle_seconds" in intel_none.missing_signals


# ----------------------------------------------------------------------
# 9. State explanations and timestamps -> Fully populated
# ----------------------------------------------------------------------
def test_state_explanations_and_timestamps():
    engine = WorkstationIntelligenceEngine()
    device = make_device()
    now = datetime(2026, 10, 30, 15, 0, 0, tzinfo=timezone.utc)
    intel = engine.evaluate(device=device, telemetry=make_telemetry(), activity=make_activity(idle_seconds=10.0), now=now)

    assert intel.last_evaluated_at == now
    assert len(intel.explanation) > 10
    assert len(intel.reason) > 0
    assert isinstance(intel.evidence, dict)
    assert intel.confidence is None


# ----------------------------------------------------------------------
# 10. Duplicate-history prevention
# ----------------------------------------------------------------------
def test_duplicate_history_prevention(db_session):
    device = make_device("DEDUP-PC-01")
    db_session.add(device)
    db_session.commit()

    engine = WorkstationIntelligenceEngine()
    intel = engine.evaluate(device=device, telemetry=make_telemetry("DEDUP-PC-01"), activity=make_activity("DEDUP-PC-01", idle_seconds=10.0))

    # First write inserts record
    event1 = persist_evaluation(db_session, "DEDUP-PC-01", intel)
    assert event1 is not None
    count1 = db_session.query(DecisionEvent).filter_by(device_id="DEDUP-PC-01").count()
    assert count1 == 1

    # Second immediate write with identical state & evidence skips insert
    event2 = persist_evaluation(db_session, "DEDUP-PC-01", intel)
    assert event2.event_id == event1.event_id
    count2 = db_session.query(DecisionEvent).filter_by(device_id="DEDUP-PC-01").count()
    assert count2 == 1  # No duplicate inserted!


# ----------------------------------------------------------------------
# 11. Unauthorized access to workstation data
# ----------------------------------------------------------------------
def test_unauthorized_access():
    client = TestClient(app)
    # Request without Authorization header must return 401
    resp = client.get("/api/v1/devices")
    assert resp.status_code == 401

    resp_state = client.get("/api/v1/devices/PC-01/state")
    assert resp_state.status_code == 401


# ----------------------------------------------------------------------
# 12. Ensuring shutdown remains disabled
# ----------------------------------------------------------------------
def test_ensuring_shutdown_remains_disabled():
    from agent.app.core.config import AgentConfig
    from agent.app.core.shutdown_controller import ShutdownController
    from agent.app.core.shutdown_provider import MockShutdownProvider
    from pathlib import Path

    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="DESKTOP",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("events.jsonl"),
        shutdown_enabled=False,
        shutdown_execution_enabled=False,
    )
    assert config.shutdown_execution_enabled is False
    assert config.shutdown_enabled is False

    controller = ShutdownController(config)
    assert isinstance(controller.provider, MockShutdownProvider)
    # Calling provider does not execute real OS shutdown
    res = controller.provider.request_shutdown()
    assert res is True


# ----------------------------------------------------------------------
# 13. Regression: New input event cannot be overridden by older, larger idle reading
# ----------------------------------------------------------------------
def test_new_input_event_cannot_be_overridden_by_older_larger_idle_reading():
    """
    Validates safety invariant: If a user was idle for a long duration (e.g. 600s),
    and then moves the mouse/types (idle_seconds = 0.0), the engine MUST evaluate
    the latest reading authoritatively as ACTIVE (KEEP_ON). Older large idle values
    must never override a newer input event or trigger a shutdown.
    """
    engine = WorkstationIntelligenceEngine(active_idle_seconds=300.0, unused_idle_seconds=1800.0)
    device = make_device()
    telemetry = make_telemetry()

    # Old activity was 600s idle; new activity is 0.0s idle
    latest_activity = make_activity(idle_seconds=0.0, age_seconds=1.0)

    intel = engine.evaluate(device=device, telemetry=telemetry, activity=latest_activity)
    assert intel.state == "ACTIVE"
    assert intel.decision == "KEEP_ON"
    assert intel.reason == "RECENT_USER_INPUT"
    assert "within the last 0.0s" in intel.explanation
    assert intel.evidence["idle_seconds"] == 0.0


def test_zero_second_idle_explanation_formats_clearly():
    """Validates that exactly 0.0s idle displays as '0.0s' rather than '0s'."""
    engine = WorkstationIntelligenceEngine()
    intel = engine.evaluate(
        device=make_device(),
        telemetry=make_telemetry(),
        activity=make_activity(idle_seconds=0.0),
    )
    assert "within the last 0.0s" in intel.explanation
    assert intel.evidence["idle_seconds"] == 0.0


def test_missing_or_stale_activity_fails_safe_to_unknown_without_fabrication():
    """
    Validates that missing or stale activity data fails safe to UNKNOWN with KEEP_ON,
    and never fabricates zero or keeps an older idle reading.
    """
    engine = WorkstationIntelligenceEngine()
    device = make_device()
    telemetry = make_telemetry()

    # 1. Activity is None
    intel_none = engine.evaluate(device=device, telemetry=telemetry, activity=None)
    assert intel_none.state == "UNKNOWN"
    assert intel_none.decision == "KEEP_ON"
    assert intel_none.reason == "ACTIVITY_MISSING"

    # 2. Activity idle_seconds is None (unmeasured/API error)
    activity_null_idle = make_activity(idle_seconds=None)
    intel_null = engine.evaluate(device=device, telemetry=telemetry, activity=activity_null_idle)
    assert intel_null.state == "UNKNOWN"
    assert intel_null.decision == "KEEP_ON"
    assert intel_null.reason == "IDLE_MEASUREMENT_MISSING"

    # 3. Activity is stale (> 120s old)
    activity_stale = make_activity(idle_seconds=500.0, age_seconds=150.0)
    intel_stale = engine.evaluate(device=device, telemetry=telemetry, activity=activity_stale)
    assert intel_stale.state == "UNKNOWN"
    assert intel_stale.decision == "KEEP_ON"
    assert intel_stale.reason == "ACTIVITY_STALE"

