import pytest
from datetime import datetime, timezone
import uuid

from agent.app.core.config import AgentConfig
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.decision import DecisionResult, Decision, WorkstationState


def get_config():
    return AgentConfig(
        device_id="PC-TEST",
        pc_number="PC-TEST",
        device_name="PC-TEST",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=__import__('pathlib').Path("buffer.jsonl"),
        shutdown_enabled=True,
        shutdown_warning_seconds=1,
        shutdown_execution_enabled=False
    )

class MockClient:
    def __init__(self):
        self.events = []
    
    def send_shutdown_event(self, payload):
        self.events.append(payload)
        return True


def test_shutdown_state_machine_simulated():
    config = get_config()
    client = MockClient()
    provider = MockShutdownProvider()
    controller = ShutdownController(config, client=client, provider=provider)
    
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    
    # 1. Candidate
    res1 = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        policy_id="pol-123"
    )
    controller.update(res1)
    
    assert controller.state == ShutdownState.CANDIDATE
    assert controller.event_id is not None
    assert len(client.events) == 1
    
    # 2. Warning / Countdown (next update keeps candidate -> moves to Warning then Countdown)
    controller.update(res1)
    assert controller.state == ShutdownState.COUNTDOWN
    assert len(client.events) == 2
    
    import time
    time.sleep(1.1)
    
    # 3. Final Recheck / Execute
    controller.update(res1)
    assert controller.state == ShutdownState.COMPLETED
    assert len(client.events) >= 3


def test_shutdown_cancellation_on_presence():
    config = get_config()
    client = MockClient()
    controller = ShutdownController(config, client=client, provider=MockShutdownProvider())
    
    res1 = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT",),
        policy_id="pol-1"
    )
    controller.update(res1)
    assert controller.state == ShutdownState.CANDIDATE
    
    # Now presence is detected
    res2 = DecisionResult(
        state=WorkstationState.ACTIVE,
        decision=Decision.KEEP_ON,
        reasons=("PRESENT",),
        policy_id="pol-1"
    )
    controller.update(res2)
    assert controller.state == ShutdownState.NOT_ELIGIBLE
    
    assert any(e["status"] == "CANCELLED" and e["cancellation_reason"] == "SAFETY_CHECK_FAILED" for e in client.events)

def test_shutdown_disabled_in_config():
    config = get_config()
    # explicitly disable
    import dataclasses
    config = dataclasses.replace(config, shutdown_enabled=False)
    
    client = MockClient()
    controller = ShutdownController(config, client=client)
    
    res1 = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT",)
    )
    controller.update(res1)
    assert controller.state == ShutdownState.NOT_ELIGIBLE
