"""Instructor commands, webcam vision and the student IPC commands."""
from __future__ import annotations

import pytest

from agent.app.core.commands import CommandRelay
from agent.app.ipc.protocol import IPCCommand
from agent.app.monitoring.presence import PresenceState
from agent.app.monitoring.vision import Detection, ReportedVision, VisionMonitor, frame_blocked


class Frame:
    """Tiny stand-in for a numpy frame: only what frame_blocked and detectors touch."""

    def __init__(self, mean: float, std: float, key: int = 0) -> None:
        self._mean, self._std, self.key, self.shape = mean, std, key, (480, 640, 3)

    def mean(self):
        return self._mean

    def std(self):
        return self._std

    def __eq__(self, other):
        return Same(isinstance(other, Frame) and other.key == self.key)


class Same:
    def __init__(self, value):
        self.value = value

    def all(self):
        return self.value


class FakeCamera:
    def __init__(self, frames):
        self.frames, self.released = list(frames), False

    def read(self):
        return self.frames.pop(0) if self.frames else None

    def release(self):
        self.released = True


class FakeDetector:
    name = "fake-dl-model"

    def __init__(self, people):
        self.people = list(people)

    def analyze(self, frame):
        count = self.people.pop(0)
        return Detection(count > 0, count, 0.9)


def test_command_relay_runs_once_directly():
    reports, locked, shown = [], [], []
    relay = CommandRelay(report=lambda *a: reports.append(a), direct=True,
                         lock=lambda: locked.append(1) or True, message=lambda t: shown.append(t) or True)
    commands = [{"command_id": "c1", "kind": "MESSAGE", "message": "Hello"}, {"command_id": "c2", "kind": "LOCK_SCREEN"},
                {"command_id": "c3", "kind": "FORMAT_DISK"}, "junk"]
    relay.receive(commands)
    relay.receive(commands)  # redelivered until the server sees a result: must not run twice
    assert shown == ["Hello"] and locked == [1]
    assert reports == [("c1", "COMPLETED", "Shown on screen"), ("c2", "COMPLETED", "Screen locked")]


def test_command_relay_queues_for_ui_in_service_mode():
    reports = []
    relay = CommandRelay(report=lambda *a: reports.append(a), direct=False)
    relay.receive([{"command_id": "c1", "kind": "LOCK_SCREEN"}])
    assert [c["command_id"] for c in relay.pending()] == ["c1"]
    assert relay.done("c1", "COMPLETED", "Screen locked") is True
    assert relay.done("c1", "COMPLETED", "again") is False and relay.pending() == []
    with pytest.raises(ValueError):
        relay.done("c1", "HACKED", "")
    assert reports == [("c1", "COMPLETED", "Screen locked")]


def test_frame_blocked_detects_covered_and_frozen():
    assert frame_blocked(Frame(5, 2), None)
    assert not frame_blocked(Frame(120, 40, key=1), None)
    assert frame_blocked(Frame(120, 40, key=1), Frame(120, 40, key=1))
    assert not frame_blocked(Frame(120, 40, key=2), Frame(120, 40, key=1))


def test_vision_monitor_needs_both_switches_and_reports_each_sample_once():
    camera = FakeCamera([Frame(120, 40, 1), Frame(120, 40, 2), Frame(3, 1, 3)])
    monitor = VisionMonitor(True, camera_factory=lambda: camera, detector_factory=lambda: FakeDetector([1, 2]))
    assert monitor.read_presence().state == PresenceState.UNKNOWN
    first = monitor.sample()
    assert (first.camera_status, first.person_present, first.people_count, first.model) == ("ACTIVE", True, 1, "fake-dl-model")
    assert monitor.read_presence().state == PresenceState.PRESENT
    assert monitor.take_unsent() is first and monitor.take_unsent() is None
    assert monitor.sample().people_count == 2
    assert monitor.sample().camera_status == "BLOCKED"
    payload = monitor.take_unsent().as_payload()
    assert payload["camera_status"] == "BLOCKED" and payload["person_present"] is None and "frame" not in payload

    off = VisionMonitor(False, camera_factory=lambda: camera, detector_factory=lambda: FakeDetector([]))
    off.apply(True)
    assert not off.active  # the PC's own config says no


def test_vision_monitor_survives_missing_camera():
    def broken():
        raise OSError("no camera")

    monitor = VisionMonitor(True, camera_factory=broken, detector_factory=lambda: FakeDetector([]))
    assert monitor.sample().camera_status == "UNAVAILABLE"
    assert monitor.read_presence().state == PresenceState.UNKNOWN


def test_reported_vision_accepts_only_valid_reports_while_on():
    vision = ReportedVision(True)
    assert vision.record({"camera_status": "ACTIVE", "person_present": True, "people_count": 1}) is False  # lab off
    vision.apply(True)
    assert vision.record({"camera_status": "ACTIVE", "person_present": False, "people_count": 0, "model": "m"})
    assert vision.read_presence().state == PresenceState.ABSENT
    for bad in ({"camera_status": "ON"}, {"camera_status": "ACTIVE", "people_count": 99},
                {"camera_status": "ACTIVE", "person_present": "yes"}, {"camera_status": "ACTIVE", "confidence": 3}):
        with pytest.raises(ValueError):
            vision.record(bad)
    vision.apply(False)
    assert vision.latest() is None


def test_student_commands_are_whitelisted_and_unprivileged():
    from agent.app.ipc.protocol import PRIVILEGED_COMMANDS

    student = {IPCCommand.RAISE_HAND, IPCCommand.CANCEL_HAND, IPCCommand.GET_HAND_STATUS, IPCCommand.GET_NOTIFICATIONS,
               IPCCommand.COMMAND_DONE, IPCCommand.GET_VISION_CONFIG, IPCCommand.VISION_REPORT}
    assert not student & PRIVILEGED_COMMANDS


def test_agent_core_applies_control_snapshot(tmp_path):
    from agent.app.core.agent_core import AgentCore
    from agent.app.core.config import AgentConfig

    config = AgentConfig("PC-01", "PC-01", "PC", "LAB", "http://localhost", 5, 15, 100, "INFO", tmp_path / "events",
                         vision_enabled=True)
    core = AgentCore(config, interactive_session=False)
    try:
        assert isinstance(core.vision, ReportedVision)
        core._apply_control({
            "commands": [{"command_id": "c1", "kind": "MESSAGE", "message": "Class ends in 5 minutes"}],
            "vision": {"enabled": True, "exam_checks": True}, "exam_mode": True,
        })
        core._last_control = {"exam_mode": True, "restrictions": {"applications": ["chatgpt.exe"], "enforce": True}}
        notices = core._ipc_notifications({})
        assert notices["exam_mode"] and notices["camera_active"]
        assert notices["commands"][0]["message"] == "Class ends in 5 minutes"
        assert core._ipc_vision_config({})["enabled"] is True
        assert core._ipc_vision_report({"observation": {"camera_status": "ACTIVE", "person_present": True,
                                                        "people_count": 1}})["accepted"] is True
        assert core._ipc_vision_report({"observation": {"camera_status": "??"}})["ok"] is False
        assert core.vision.read_presence().state == PresenceState.PRESENT

        seen = []
        core.content_guard.check = lambda policy: seen.append(policy) or []
        core.session_watcher.poll = lambda: []
        core.check_security()
        assert seen == [{"restricted_applications": ["chatgpt.exe"], "enforce_restrictions": True}]

        core._apply_control({"commands": [], "vision": {"enabled": False}})
        assert not core.vision.active and core._ipc_vision_config({})["enabled"] is False
        core._apply_control(None)  # offline keeps the last state
    finally:
        core.client.close()
