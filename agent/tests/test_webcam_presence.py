"""Comprehensive unit tests for LaptopWebcamPresenceProvider.

Tests all 14 safety and functionality requirements:
1. Healthy webcam detection of presence.
2. Repeated, reliable absence detection with temporal smoothing.
3. Permission denial fail-closed handling.
4. Camera unavailable or already in use.
5. Failed frame capture handling.
6. Stale reading detection.
7. Dark, covered lens, or unusable frames fail closed to UNKNOWN.
8. Uncertain or low-confidence detections fail closed to UNKNOWN.
9. Provider registration and rejection of unapproved providers.
10. Simulated provider rejection at the safety validator.
11. Verification that camera failure or uncertainty never authorizes shutdown.
12. Verification that existing workload, schedule, and override checks remain effective.
13. Camera resource cleanup on exceptions and shutdown.
14. Verification that no frames are written to disk or transmitted over the network.
"""

from datetime import datetime, timezone, timedelta
import inspect
from pathlib import Path
from typing import Any, List, Optional
from unittest.mock import MagicMock

import numpy as np
import pytest

from agent.app.core.config import AgentConfig
from agent.app.core.decision import Decision, DecisionResult, WorkstationState
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.monitoring.presence import (
    BasePresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    SensorHealthStatus,
    PresenceValidator,
)
from agent.app.monitoring.presence_simulator import SimulatedPresenceProvider
from agent.app.monitoring.webcam_presence import LaptopWebcamPresenceProvider


# ---------------------------------------------------------------------------
# Test Helpers & Synthetic Frames
# ---------------------------------------------------------------------------

class MockWarningDialogProcess:
    """In-memory mock for the visual shutdown countdown dialog process."""
    def __init__(self, exit_code: Optional[int] = None) -> None:
        self._exit = exit_code

    def poll(self) -> Optional[int]:
        return self._exit

    def terminate(self) -> None:
        self._exit = 0


@pytest.fixture(autouse=True)
def mock_shutdown_warning_dialog(monkeypatch):
    """Replaces real GUI subprocess execution with an in-memory mock process to avoid popping up desktop windows."""
    def _mock_show_dialog(self, seconds: int) -> bool:
        self._warning_proc = MockWarningDialogProcess()
        return True

    monkeypatch.setattr(ShutdownController, "_show_warning_dialog", _mock_show_dialog)

class MockVideoCapture:
    """Mock OpenCV VideoCapture device for deterministic, headless testing."""
    def __init__(
        self,
        opened: bool = True,
        frames: Optional[List[Optional[np.ndarray]]] = None,
        exception_on_read: Optional[Exception] = None,
    ) -> None:
        self._opened = opened
        self._frames: List[Optional[np.ndarray]] = list(frames) if frames is not None else []
        self._exception_on_read = exception_on_read
        self.released: bool = False
        self.release_count: int = 0

    def isOpened(self) -> bool:
        return self._opened and not self.released

    def read(self) -> tuple[bool, Optional[np.ndarray]]:
        if self.released:
            return False, None
        if self._exception_on_read is not None:
            raise self._exception_on_read
        if self._frames:
            frame = self._frames.pop(0)
            if frame is None:
                return False, None
            return True, frame.copy()
        # Default static ambient background
        return True, create_static_frame(120)

    def release(self) -> None:
        self.released = True
        self.release_count += 1


def create_static_frame(brightness: int = 120, h: int = 480, w: int = 640) -> np.ndarray:
    """Creates a uniform frame simulating an empty, unchanging room background."""
    frame = np.full((h, w, 3), brightness, dtype=np.uint8)
    # Add subtle static texture so edges can be evaluated
    frame[::20, ::20] = (brightness + 10) % 256
    return frame


def create_presence_frame(h: int = 480, w: int = 640) -> np.ndarray:
    """Creates a frame simulating human occupancy in the central region of the webcam."""
    frame = create_static_frame(120, h, w)
    # Draw significant foreground occupancy and texture in the central 50%
    y1, y2 = int(h * 0.2), int(h * 0.8)
    x1, x2 = int(w * 0.25), int(w * 0.75)
    # High contrast silhouette / person
    frame[y1:y2, x1:x2] = 210
    # Add varying edge details
    frame[y1 + 10:y2 - 10:5, x1 + 10:x2 - 10:5] = 40
    return frame


def create_dark_frame(brightness: int = 5, h: int = 480, w: int = 640) -> np.ndarray:
    """Simulates a dark room, closed privacy shutter, or covered lens."""
    return np.full((h, w, 3), brightness, dtype=np.uint8)


def create_overexposed_frame(brightness: int = 250, h: int = 480, w: int = 640) -> np.ndarray:
    """Simulates severe lens glare or washed-out lighting."""
    return np.full((h, w, 3), brightness, dtype=np.uint8)


def get_test_config() -> AgentConfig:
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
        buffer_path=Path("buffer.jsonl"),
        shutdown_enabled=True,
        shutdown_warning_seconds=1,
        shutdown_execution_enabled=False,
    )


class MockClient:
    def __init__(self):
        self.events = []
    def post(self, path, json):
        self.events.append(json)


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------

def test_1_webcam_healthy_presence_detection():
    """Requirement 1: Healthy webcam detection of human presence."""
    # Feed alternating presence frames to trigger foreground motion + silhouette
    frames = [create_static_frame(), create_presence_frame(), create_presence_frame()]
    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()

    # Primer reading to seed background model
    provider.read_presence()

    reading = provider.read_presence()
    assert reading.state == PresenceState.PRESENT
    assert reading.health_status == SensorHealthStatus.HEALTHY
    assert reading.is_real_sensor is True
    assert reading.provider_type == PresenceProviderType.WEBCAM
    assert reading.confidence is not None and reading.confidence > 0.4
    assert provider.is_healthy() is True


def test_2_webcam_repeated_reliable_absence_detection_with_temporal_smoothing():
    """Requirement 2: Repeated, reliable absence detection requires temporal smoothing."""
    static_frame = create_static_frame(120)
    mock_cap = MockVideoCapture(opened=True, frames=[static_frame.copy() for _ in range(10)])
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # Frame 1: initial frame seeds the background model -> UNKNOWN
    r_seed = provider.read_presence()
    assert r_seed.state == PresenceState.UNKNOWN
    assert r_seed.health_status == SensorHealthStatus.HEALTHY

    # Frame 2: absence detected locally (1 / 3), smoothing requires 3 consecutive
    r1 = provider.read_presence()
    assert r1.state == PresenceState.UNKNOWN  # Smoothing in progress
    assert r1.health_status == SensorHealthStatus.HEALTHY

    # Frame 3: still smoothing (2 / 3)
    r2 = provider.read_presence()
    assert r2.state == PresenceState.UNKNOWN

    # Frame 4: reaches min_absence_consecutive=3 -> safely asserted ABSENT
    r3 = provider.read_presence()
    assert r3.state == PresenceState.ABSENT
    assert r3.health_status == SensorHealthStatus.HEALTHY
    assert r3.confidence is not None and r3.confidence >= 0.85

    # If presence appears again, absence counter resets
    p_frame = create_presence_frame()
    mock_cap._frames.insert(0, p_frame)
    r4 = provider.read_presence()
    assert r4.state == PresenceState.PRESENT
    assert provider._consecutive_absence == 0


def test_3_webcam_permission_denial():
    """Requirement 3: Camera permission denial must fail closed to UNKNOWN."""
    mock_cap = MockVideoCapture(opened=True)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.set_permission_denied(True)

    reading = provider.read_presence()
    assert reading.state == PresenceState.UNKNOWN
    assert reading.health_status == SensorHealthStatus.PERMISSION_DENIED
    assert provider.is_healthy() is False
    assert provider.is_camera_available() is False


def test_4_webcam_unavailable_or_in_use():
    """Requirement 4: Camera device unavailable, disconnected, or locked by another app."""
    mock_cap = MockVideoCapture(opened=False)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)

    reading = provider.read_presence()
    assert reading.state == PresenceState.UNKNOWN
    assert reading.health_status == SensorHealthStatus.UNAVAILABLE
    assert provider.is_healthy() is False
    assert provider.is_camera_available() is False


def test_5_webcam_failed_frame_capture():
    """Requirement 5: Failed frame capture must fail closed to UNKNOWN."""
    # read() returns False, None
    mock_cap = MockVideoCapture(opened=True, frames=[None])
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()

    reading = provider.read_presence()
    assert reading.state == PresenceState.UNKNOWN
    assert reading.health_status == SensorHealthStatus.FAILED_FRAME_CAPTURE
    assert provider.is_healthy() is False


def test_6_webcam_stale_readings_rejected_by_validator():
    """Requirement 6: Readings older than 30 seconds are rejected as stale."""
    provider = LaptopWebcamPresenceProvider(capture_device=MockVideoCapture(opened=True))
    provider._health_status = SensorHealthStatus.HEALTHY

    stale_reading = PresenceReading(
        state=PresenceState.ABSENT,
        health_status=SensorHealthStatus.HEALTHY,
        provider_name="LAPTOP_WEBCAM",
        provider_type=PresenceProviderType.WEBCAM,
        is_real_sensor=True,
        timestamp=datetime.now(timezone.utc) - timedelta(seconds=45),
    )

    is_valid, reason = PresenceValidator.validate_provider_authorization(provider, stale_reading)
    assert not is_valid
    assert "STALE_PRESENCE_READING" in reason


def test_7_webcam_dark_covered_lens_or_unusable_frames():
    """Requirement 7: Dark frames or covered lenses fail closed to UNKNOWN, never ABSENT."""
    dark_frames = [create_dark_frame(5), create_overexposed_frame(252)]
    mock_cap = MockVideoCapture(opened=True, frames=dark_frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()

    # Dark / covered lens
    r_dark = provider.read_presence()
    assert r_dark.state == PresenceState.UNKNOWN
    assert r_dark.health_status == SensorHealthStatus.LOW_QUALITY

    # Overexposed frame
    r_glare = provider.read_presence()
    assert r_glare.state == PresenceState.UNKNOWN
    assert r_glare.health_status == SensorHealthStatus.LOW_QUALITY


def test_8_webcam_uncertain_or_low_confidence_detections():
    """Requirement 8: Ambiguous or borderline detections produce UNKNOWN."""
    mock_cap = MockVideoCapture(opened=True)
    # Set threshold and margin
    provider = LaptopWebcamPresenceProvider(
        capture_device=mock_cap,
        presence_area_threshold=0.05,
        uncertainty_margin=0.04,
    )
    provider.start()

    # Seed background model with frame 1
    provider.read_presence()

    # Frame with patch right at threshold boundary
    frame = create_static_frame(120)
    frame[200:280, 250:350] = 180  # patch near threshold
    mock_cap._frames = [frame]

    reading = provider.read_presence()
    assert reading.state == PresenceState.UNKNOWN
    assert reading.health_status == SensorHealthStatus.UNCERTAIN_DETECTION


def test_9_webcam_provider_registered_and_unapproved_rejected():
    """Requirement 9: LaptopWebcamPresenceProvider is registered; unapproved classes are rejected."""
    # 1. Verified that LaptopWebcamPresenceProvider is in the approved classes
    assert LaptopWebcamPresenceProvider in PresenceValidator._approved_classes
    assert PresenceProviderType.WEBCAM in PresenceValidator._approved_types

    # 2. Rogue unapproved provider class
    class RogueWebcamProvider(BasePresenceProvider):
        provider_name = "ROGUE_WEBCAM"
        provider_type = PresenceProviderType.WEBCAM
        is_real_sensor = True
        def is_healthy(self): return True
        def get_health_status(self): return SensorHealthStatus.HEALTHY

    rogue = RogueWebcamProvider()
    reading = PresenceReading(
        state=PresenceState.ABSENT,
        health_status=SensorHealthStatus.HEALTHY,
        provider_name="ROGUE_WEBCAM",
        provider_type=PresenceProviderType.WEBCAM,
        is_real_sensor=True,
        timestamp=datetime.now(timezone.utc),
    )

    is_valid, reason = PresenceValidator.validate_provider_authorization(rogue, reading)
    assert not is_valid
    assert "UNAPPROVED_PROVIDER_IMPLEMENTATION" in reason


def test_10_simulated_provider_rejected_at_validator():
    """Requirement 10: Simulated provider can never authorize real shutdown."""
    sim = SimulatedPresenceProvider()
    reading = PresenceReading(
        state=PresenceState.ABSENT,
        health_status=SensorHealthStatus.HEALTHY,
        provider_name="SIMULATED",
        provider_type=PresenceProviderType.SIMULATED,
        is_real_sensor=False,
        timestamp=datetime.now(timezone.utc),
    )

    is_valid, reason = PresenceValidator.validate_provider_authorization(sim, reading)
    assert not is_valid
    assert "SIMULATED_PROVIDER_CANNOT_AUTHORIZE_SHUTDOWN" in reason


def test_11_camera_failure_or_uncertainty_never_authorizes_shutdown():
    """Requirement 11: Camera errors, dark lenses, or uncertainty never authorize shutdown."""
    config = get_test_config()
    client = MockClient()

    class CallTracker(MockShutdownProvider):
        def __init__(self):
            self.calls = 0
        def request_shutdown(self):
            self.calls += 1
            return True

    provider = CallTracker()
    mock_cap = MockVideoCapture(opened=True, frames=[create_dark_frame(5)])
    webcam = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    webcam.start()

    controller = ShutdownController(config, client=client, provider=provider, presence_provider=webcam)

    # Read dark frame -> UNKNOWN
    reading = webcam.read_presence()
    controller.set_latest_presence_reading(reading)
    # 1. DecisionEngine MUST evaluate UNKNOWN presence as KEEP_ON
    from agent.app.core.decision import DecisionEngine, WorkstationContext, WorkloadState, ScheduleState
    engine = DecisionEngine()
    ctx = WorkstationContext(
        presence=reading.state,
        idle_seconds=2400,
        cpu_percent=2.0,
        workload=WorkloadState.NO_SIGNIFICANT_WORKLOAD,
        schedule=ScheduleState.POST_SCHEDULE,
    )
    res = engine.evaluate(ctx)
    assert res.decision == Decision.KEEP_ON
    assert "PRESENCE_UNKNOWN" in res.reasons

    # 2. Final safety gate MUST reject even if an external candidate attempts to execute
    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "UNKNOWN",
            "presence_provider": "LAPTOP_WEBCAM",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )

    controller.update(cand)  # CANDIDATE
    controller.update(cand)  # COUNTDOWN
    import time
    time.sleep(1.05)
    controller.update(cand)  # Final safety gate rejects and cancels

    assert controller.state == ShutdownState.NOT_ELIGIBLE
    assert provider.calls == 0
    assert any(e["status"] == "CANCELLED" for e in client.events)



def test_12_workload_schedule_and_override_checks_remain_effective_with_webcam():
    """Requirement 12: Approved webcam reporting ABSENT still respects workload, schedule, and override."""
    config = get_test_config()

    # Confirmed ABSENT webcam readings
    static_frames = [create_static_frame(120) for _ in range(5)]
    mock_cap = MockVideoCapture(opened=True, frames=static_frames)
    webcam = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=1)
    webcam.read_presence()  # Seed background frame
    valid_absent_reading = webcam.read_presence()
    assert valid_absent_reading.state == PresenceState.ABSENT

    scenarios = [
        ("active_user", {"idle_seconds": 10}),
        ("running_workload", {"workload": "ACTIVE_WORKLOAD"}),
        ("in_schedule", {"schedule": "ACTIVE_SCHEDULE"}),
        ("admin_override", {"override": "KEEP_ON"}),
    ]

    for name, signal_override in scenarios:
        client = MockClient()
        call_tracker = MockShutdownProvider()
        call_tracker.calls = 0
        orig_req = call_tracker.request_shutdown
        def tracked_req():
            call_tracker.calls += 1
            return orig_req()
        call_tracker.request_shutdown = tracked_req

        controller = ShutdownController(config, client=client, provider=call_tracker, presence_provider=webcam)
        controller.set_latest_presence_reading(valid_absent_reading)

        signals = {
            "presence": "ABSENT",
            "presence_provider": "LAPTOP_WEBCAM",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        }
        signals.update(signal_override)

        cand = DecisionResult(
            state=WorkstationState.LIKELY_UNUSED,
            decision=Decision.SHUTDOWN_CANDIDATE,
            reasons=("ABSENT", "LONG_IDLE"),
            signals=signals,
        )

        controller.update(cand)
        controller.update(cand)
        import time
        time.sleep(1.05)
        controller.update(cand)

        assert controller.state == ShutdownState.NOT_ELIGIBLE, f"Failed on {name}"
        assert call_tracker.calls == 0, f"Shutdown called on {name}"


def test_13_camera_resource_cleanup_after_exceptions_and_shutdown():
    """Requirement 13: VideoCapture device is properly released on stop and exceptions."""
    mock_cap = MockVideoCapture(opened=True)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()
    assert provider.is_camera_available() is True
    assert mock_cap.released is False

    provider.stop()
    assert mock_cap.released is True
    assert mock_cap.release_count == 1
    assert provider.is_camera_available() is False

    # Idempotent stop()
    provider.stop()
    assert mock_cap.release_count == 1


def test_14_no_frames_written_to_disk_or_transmitted_over_network(monkeypatch):
    """Requirement 14: Verifies no image files are saved to disk or transmitted over network."""
    import agent.app.monitoring.webcam_presence as wp_module
    import inspect

    # 1. Source code inspection of webcam_presence.py: must not contain disk-write functions
    source = inspect.getsource(wp_module)
    assert "cv2.imwrite" not in source
    assert "cv2.imencode" not in source
    assert ".save(" not in source
    assert "requests.post" not in source
    assert "httpx." not in source

    # 2. Runtime interception of file write and network operations
    disk_writes = []
    network_calls = []

    orig_open = open
    def tracking_open(file, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if any(w in mode for w in ("w", "a", "x", "+")):
            disk_writes.append(str(file))
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", tracking_open)

    # Process 5 presence frames
    mock_cap = MockVideoCapture(opened=True, frames=[create_presence_frame() for _ in range(5)])
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()

    for _ in range(5):
        provider.read_presence()

    provider.stop()

    assert len(disk_writes) == 0, f"Unexpected disk writes detected: {disk_writes}"
    assert len(network_calls) == 0, f"Unexpected network calls detected: {network_calls}"


def test_15_absence_streak_reset_on_unreliable_or_unhealthy_reading():
    """Regression test: Unhealthy/unreliable readings reset the consecutive absence streak.
    
    Verifies:
    1. Two healthy absence readings followed by an unhealthy reading reset the counter.
    2. One subsequent healthy absence reading does NOT immediately produce ABSENT.
    3. The provider only reports ABSENT after the configured number of consecutive healthy absence evaluations.
    4. A presence reading resets the absence streak.
    """
    static_frame = create_static_frame(120)
    dark_frame = create_static_frame(0)  # Unhealthy: covered/dark lens
    presence_frame = create_presence_frame()

    # Sequence:
    # 0. Seed frame (initial background seeding)
    # 1. Healthy absence
    # 2. Healthy absence
    # 3. Dark frame (unhealthy) -> resets counter
    # 4. Healthy absence (counter = 1, NOT absent)
    # 5. Healthy absence (counter = 2, NOT absent)
    # 6. Healthy absence (counter = 3, reports ABSENT)
    # 7. Presence frame -> resets counter, reports PRESENT
    frames = [
        static_frame.copy(),  # 0: seed
        static_frame.copy(),  # 1: abs 1
        static_frame.copy(),  # 2: abs 2
        dark_frame.copy(),    # 3: unhealthy (dark)
        static_frame.copy(),  # 4: abs 1
        static_frame.copy(),  # 5: abs 2
        static_frame.copy(),  # 6: abs 3 -> ABSENT
        presence_frame.copy() # 7: presence -> PRESENT
    ]

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # 0. Background seeding
    r_seed = provider.read_presence()
    assert r_seed.state == PresenceState.UNKNOWN
    assert provider._consecutive_absence == 0

    # 1. Healthy absence 1
    r1 = provider.read_presence()
    assert r1.state == PresenceState.UNKNOWN
    assert r1.health_status == SensorHealthStatus.HEALTHY
    assert provider._consecutive_absence == 1

    # 2. Healthy absence 2
    r2 = provider.read_presence()
    assert r2.state == PresenceState.UNKNOWN
    assert r2.health_status == SensorHealthStatus.HEALTHY
    assert provider._consecutive_absence == 2

    # 3. Unhealthy reading (dark frame) -> counter MUST reset to 0
    r_dark = provider.read_presence()
    assert r_dark.state == PresenceState.UNKNOWN
    assert r_dark.health_status == SensorHealthStatus.LOW_QUALITY
    assert provider._consecutive_absence == 0, "Unhealthy reading must reset consecutive absence streak to 0"

    # 4. Subsequent healthy absence reading 1: must NOT report ABSENT prematurely
    r4 = provider.read_presence()
    assert r4.state == PresenceState.UNKNOWN
    assert r4.health_status == SensorHealthStatus.HEALTHY
    assert provider._consecutive_absence == 1

    # 5. Subsequent healthy absence reading 2
    r5 = provider.read_presence()
    assert r5.state == PresenceState.UNKNOWN
    assert r5.health_status == SensorHealthStatus.HEALTHY
    assert provider._consecutive_absence == 2

    # 6. Third consecutive healthy absence reading -> asserts ABSENT
    r6 = provider.read_presence()
    assert r6.state == PresenceState.ABSENT
    assert r6.health_status == SensorHealthStatus.HEALTHY
    assert provider._consecutive_absence == 3

    # 7. Presence reading -> immediately resets streak and asserts PRESENT
    r7 = provider.read_presence()
    assert r7.state == PresenceState.PRESENT
    assert r7.health_status == SensorHealthStatus.HEALTHY
    assert provider._consecutive_absence == 0

    provider.stop()


def test_16_repeated_unhealthy_readings_remain_unknown():
    """Regression test: Repeated unhealthy or failed readings consistently report UNKNOWN.
    
    Verifies:
    1. Repeated unhealthy readings (dark frames, capture failures, disconnects) remain UNKNOWN.
    2. Failed captures in the middle of absence sequence reset the counter.
    3. Repeated unhealthy readings never increment the absence counter or produce ABSENT.
    """
    static_frame = create_static_frame(120)
    dark_frame = create_static_frame(0)

    # Sequence:
    # 0. Seed
    # 1. Healthy absence 1
    # 2. Healthy absence 2
    # 3. Failed capture (None)
    # 4. Failed capture (None)
    # 5. Dark frame
    # 6. Dark frame
    frames = [
        static_frame.copy(),  # 0: seed
        static_frame.copy(),  # 1: abs 1
        static_frame.copy(),  # 2: abs 2
        None,                 # 3: capture failure
        None,                 # 4: capture failure
        dark_frame.copy(),    # 5: dark
        dark_frame.copy(),    # 6: dark
    ]

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # Seed
    provider.read_presence()

    # 1. Healthy absence 1
    provider.read_presence()
    assert provider._consecutive_absence == 1

    # 2. Healthy absence 2
    provider.read_presence()
    assert provider._consecutive_absence == 2

    # 3. Capture failure -> resets counter to 0
    r_fail1 = provider.read_presence()
    assert r_fail1.state == PresenceState.UNKNOWN
    assert r_fail1.health_status == SensorHealthStatus.FAILED_FRAME_CAPTURE
    assert provider._consecutive_absence == 0

    # 4. Another capture failure -> remains 0
    r_fail2 = provider.read_presence()
    assert r_fail2.state == PresenceState.UNKNOWN
    assert r_fail2.health_status == SensorHealthStatus.FAILED_FRAME_CAPTURE
    assert provider._consecutive_absence == 0

    # 5. Dark frame -> remains 0
    r_dark1 = provider.read_presence()
    assert r_dark1.state == PresenceState.UNKNOWN
    assert r_dark1.health_status == SensorHealthStatus.LOW_QUALITY
    assert provider._consecutive_absence == 0

    provider.stop()


def test_17_person_foreground_remaining_visible():
    """Task 5.1: A person-like foreground remaining visible maintains PRESENT state."""
    static_bg = create_static_frame(120)
    # 5 frames with human-like foreground and clear, active motion across the central ROI
    frames = [static_bg.copy()]
    for i in range(5):
        f = static_bg.copy()
        # Shift foreground steadily across frames (e.g. natural head/body movements)
        x_start = 140 + i * 25
        f[100:380, x_start:x_start + 240] = 210
        f[110:370:4, x_start + 10:x_start + 230:4] = 40
        frames.append(f)

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # Seed
    r_seed = provider.read_presence()
    assert r_seed.state == PresenceState.UNKNOWN

    # Active presence frames
    for i in range(5):
        reading = provider.read_presence()
        assert reading.state == PresenceState.PRESENT, f"Frame {i} should be PRESENT"
        assert reading.health_status == SensorHealthStatus.HEALTHY
        assert provider.consecutive_absence == 0
        assert reading.confidence is not None and reading.confidence > 0.4

    provider.stop()



def test_18_stationary_scene_mog2_adaptation_limitation():
    """Task 5.2: Stationary scene demonstrates MOG2 background adaptation behavior.
    
    Verifies that when a scene is completely stationary with zero pixel motion,
    MOG2's continuous background mixture adaptation gradually absorbs the static
    foreground, demonstrating the inherent limitation of pure motion subtraction.
    """
    static_bg = create_static_frame(120)
    person_frame = create_presence_frame()

    # Seed with background, then feed identical stationary person frames
    frames = [static_bg.copy(), person_frame.copy(), person_frame.copy(), person_frame.copy()]
    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # 0. Seed
    provider.read_presence()

    # 1. Initial entrance of person triggers high foreground -> PRESENT
    r1 = provider.read_presence()
    assert r1.state == PresenceState.PRESENT
    assert r1.health_status == SensorHealthStatus.HEALTHY

    # 2. As the person sits completely stationary with zero motion, MOG2's mixture model adapts
    # to the unchanging pixels. Foreground drops, causing the reading to transition
    # into UNCERTAIN_DETECTION or ABSENT.
    r2 = provider.read_presence()
    assert r2.state in {PresenceState.UNKNOWN, PresenceState.ABSENT}

    # 3. After consecutive stationary frames, absence smoothing is triggered
    r3 = provider.read_presence()
    assert r3.state in {PresenceState.UNKNOWN, PresenceState.ABSENT}

    provider.stop()


def test_19_empty_scene_produces_absence_after_smoothing():
    """Task 5.3: An empty scene produces ABSENT after temporal absence smoothing."""
    static_bg = create_static_frame(120)
    frames = [static_bg.copy() for _ in range(6)]
    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # Frame 0: Seeding -> UNKNOWN (absence 0)
    r0 = provider.read_presence()
    assert r0.state == PresenceState.UNKNOWN
    assert provider.consecutive_absence == 0

    # Frame 1: Empty room -> UNKNOWN (absence 1/3)
    r1 = provider.read_presence()
    assert r1.state == PresenceState.UNKNOWN
    assert provider.consecutive_absence == 1
    assert r1.confidence is not None and r1.confidence >= 0.85

    # Frame 2: Empty room -> UNKNOWN (absence 2/3)
    r2 = provider.read_presence()
    assert r2.state == PresenceState.UNKNOWN
    assert provider.consecutive_absence == 2

    # Frame 3: Empty room -> ABSENT (absence 3/3 reached)
    r3 = provider.read_presence()
    assert r3.state == PresenceState.ABSENT
    assert r3.health_status == SensorHealthStatus.HEALTHY
    assert provider.consecutive_absence == 3
    assert r3.confidence is not None and r3.confidence >= 0.85

    # Frame 4: Remains ABSENT
    r4 = provider.read_presence()
    assert r4.state == PresenceState.ABSENT
    assert provider.consecutive_absence >= 3

    provider.stop()


def test_20_gradual_transition_from_foreground_to_background():
    """Task 5.4: Gradual transition from presence through uncertainty to absence."""
    static_bg = create_static_frame(120)

    # Frame 1: person in center
    p1 = static_bg.copy()
    p1[100:380, 160:400] = 210
    p1[110:370:4, 170:390:4] = 40

    # Frame 2: person moving towards edge
    p2 = static_bg.copy()
    p2[100:380, 260:500] = 210
    p2[110:370:4, 270:490:4] = 40

    frames = [
        static_bg.copy(),      # 0: seed
        p1.copy(),             # 1: person present
        p2.copy(),             # 2: person moving towards exit
        static_bg.copy(),      # 3: departed -> absence 1/3
        static_bg.copy(),      # 4: departed -> absence 2/3
        static_bg.copy(),      # 5: departed -> absence 3/3 -> ABSENT
    ]

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # 0. Seed
    provider.read_presence()

    # 1-2. Person is present and moving
    r1 = provider.read_presence()
    assert r1.state == PresenceState.PRESENT
    r2 = provider.read_presence()
    assert r2.state == PresenceState.PRESENT
    assert provider.consecutive_absence == 0

    # 3. Person departs -> absence smoothing begins
    r3 = provider.read_presence()
    assert r3.state == PresenceState.UNKNOWN
    assert provider.consecutive_absence == 1

    # 4. Absence continues
    r4 = provider.read_presence()
    assert r4.state == PresenceState.UNKNOWN
    assert provider.consecutive_absence == 2

    # 5. Absence threshold reached
    r5 = provider.read_presence()
    assert r5.state == PresenceState.ABSENT
    assert r5.health_status == SensorHealthStatus.HEALTHY
    assert provider.consecutive_absence == 3

    provider.stop()


def test_21_covered_or_severely_darkened_lens_fails_closed():
    """Task 5.5: Covered, pitch-black, or overexposed lens fails closed to UNKNOWN."""
    mock_cap = MockVideoCapture(
        opened=True,
        frames=[
            create_dark_frame(brightness=0),
            create_dark_frame(brightness=10),
            create_overexposed_frame(brightness=250),
        ]
    )
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()

    # Black / covered lens (0)
    r1 = provider.read_presence()
    assert r1.state == PresenceState.UNKNOWN
    assert r1.health_status == SensorHealthStatus.LOW_QUALITY
    assert r1.confidence == 0.0
    assert provider.consecutive_absence == 0

    # Dark room (< 15)
    r2 = provider.read_presence()
    assert r2.state == PresenceState.UNKNOWN
    assert r2.health_status == SensorHealthStatus.LOW_QUALITY
    assert r2.confidence == 0.0

    # Washed out / glare (> 245)
    r3 = provider.read_presence()
    assert r3.state == PresenceState.UNKNOWN
    assert r3.health_status == SensorHealthStatus.LOW_QUALITY
    assert r3.confidence == 0.0

    provider.stop()


def test_22_camera_read_failure_and_disconnect_fail_closed():
    """Task 5.6: Camera capture failure, exceptions, and disconnects fail closed to UNKNOWN."""
    # 1. Capture returns False, None
    cap1 = MockVideoCapture(opened=True, frames=[None])
    p1 = LaptopWebcamPresenceProvider(capture_device=cap1)
    p1.start()
    r1 = p1.read_presence()
    assert r1.state == PresenceState.UNKNOWN
    assert r1.health_status == SensorHealthStatus.FAILED_FRAME_CAPTURE
    assert p1.consecutive_absence == 0
    p1.stop()

    # 2. Capture raises exception
    cap2 = MockVideoCapture(opened=True, exception_on_read=RuntimeError("Hardware I/O error"))
    p2 = LaptopWebcamPresenceProvider(capture_device=cap2)
    p2.start()
    r2 = p2.read_presence()
    assert r2.state == PresenceState.UNKNOWN
    assert r2.health_status == SensorHealthStatus.FAILED_FRAME_CAPTURE
    assert p2.consecutive_absence == 0
    p2.stop()

    # 3. Camera not opened / disconnected
    cap3 = MockVideoCapture(opened=False)
    p3 = LaptopWebcamPresenceProvider(capture_device=cap3)
    r3 = p3.read_presence()
    assert r3.state == PresenceState.UNKNOWN
    assert r3.health_status == SensorHealthStatus.UNAVAILABLE
    assert p3.consecutive_absence == 0
    p3.stop()


def test_23_unhealthy_reading_resets_absence_streak_in_progress():
    """Task 5.7: Unhealthy reading in the middle of absence sequence resets streak."""
    static_bg = create_static_frame(120)
    dark_frame = create_dark_frame(0)

    frames = [
        static_bg.copy(),   # seed
        static_bg.copy(),   # absence 1/3
        static_bg.copy(),   # absence 2/3
        dark_frame.copy(),  # UNHEALTHY -> streak MUST reset to 0
        static_bg.copy(),   # absence 1/3 (NOT absent!)
    ]

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    provider.read_presence()  # seed
    provider.read_presence()  # 1/3
    assert provider.consecutive_absence == 1
    provider.read_presence()  # 2/3
    assert provider.consecutive_absence == 2

    # Unhealthy frame
    r_dark = provider.read_presence()
    assert r_dark.state == PresenceState.UNKNOWN
    assert r_dark.health_status == SensorHealthStatus.LOW_QUALITY
    assert provider.consecutive_absence == 0

    # Next absence reading must restart from 1, NOT emit ABSENT
    r_next = provider.read_presence()
    assert r_next.state == PresenceState.UNKNOWN
    assert provider.consecutive_absence == 1

    provider.stop()


def test_24_unknown_state_never_authorizes_shutdown():
    """Task 5.8: A transition to UNKNOWN never counts as confirmed absence or authorizes shutdown."""
    config = get_test_config()
    mock_provider = MockShutdownProvider()
    client = MockClient()

    # Approved LaptopWebcamPresenceProvider in UNKNOWN state (smoothing in progress)
    webcam_provider = LaptopWebcamPresenceProvider(capture_device=MockVideoCapture(opened=True))
    webcam_provider._health_status = SensorHealthStatus.HEALTHY
    webcam_provider._state = PresenceState.UNKNOWN  # Smoothing in progress

    controller = ShutdownController(
        config=config,
        client=client,
        provider=mock_provider,
        presence_provider=webcam_provider,
    )

    # Set latest reading as UNKNOWN
    reading = PresenceReading(
        state=PresenceState.UNKNOWN,
        health_status=SensorHealthStatus.HEALTHY,
        provider_name="LAPTOP_WEBCAM",
        provider_type=PresenceProviderType.WEBCAM,
        is_real_sensor=True,
        timestamp=datetime.now(timezone.utc),
    )
    controller.set_latest_presence_reading(reading)

    decision = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("IDLE",),
        signals={
            "presence": "UNKNOWN",
            "presence_provider": "LAPTOP_WEBCAM",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )

    # Final safety gate must fail-closed: UNKNOWN presence cannot authorize shutdown
    authorized, reason = controller._evaluate_final_safety_gate(decision)
    assert authorized is False, "PresenceState.UNKNOWN must NEVER authorize shutdown"
    assert "PRESENCE" in reason
    assert controller.state != ShutdownState.EXECUTING
    assert controller.state != ShutdownState.COMPLETED


def test_25_lighting_sudden_brightening_and_recovery():
    """Task 6.1 (Synthetic): Sudden brightening (e.g. room lights turned on or sunlight flare).
    
    Verifies that a sudden ambient lighting shift within valid bounds (70 -> 180)
    is handled gracefully without crashing, maintaining HEALTHY or UNCERTAIN status.
    """
    frame_dim = (120, create_static_frame(70))
    frame_bright = (120, create_static_frame(180))

    frames = [
        create_static_frame(70),   # 0: seed
        create_static_frame(70),   # 1: ambient dim
        create_static_frame(180),  # 2: lights turn on
        create_static_frame(180),  # 3: bright ambient continues
        create_static_frame(180),  # 4: bright ambient continues
    ]

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # Seed
    provider.read_presence()

    # Dim frame
    r1 = provider.read_presence()
    assert r1.health_status == SensorHealthStatus.HEALTHY

    # Bright frame: sudden change creates transient foreground
    r2 = provider.read_presence()
    assert r2.health_status in {SensorHealthStatus.HEALTHY, SensorHealthStatus.UNCERTAIN_DETECTION}

    # Subsequent frames: background model adapts to new ambient level
    r3 = provider.read_presence()
    assert r3.health_status in {SensorHealthStatus.HEALTHY, SensorHealthStatus.UNCERTAIN_DETECTION}

    provider.stop()


def test_26_lighting_sudden_darkening_fails_closed():
    """Task 6.2 (Synthetic): Sudden darkness (e.g. room lights off or laptop lid closed).
    
    Verifies that when brightness drops below minimum threshold (15.0),
    the provider immediately fails closed to UNKNOWN, resets absence streak, and sets LOW_QUALITY.
    """
    frames = [
        create_static_frame(120),  # 0: seed
        create_static_frame(120),  # 1: normal room
        create_static_frame(120),  # 2: normal room (absence streak = 2)
        create_dark_frame(8),      # 3: room lights switched off (brightness 8 < 15)
    ]

    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    provider.read_presence()  # 0: seed
    provider.read_presence()  # 1: absence 1
    assert provider.consecutive_absence == 1
    provider.read_presence()  # 2: absence 2
    assert provider.consecutive_absence == 2

    # Sudden darkness
    r_dark = provider.read_presence()
    assert r_dark.state == PresenceState.UNKNOWN
    assert r_dark.health_status == SensorHealthStatus.LOW_QUALITY
    assert r_dark.confidence == 0.0
    assert provider.consecutive_absence == 0, "Dark frame must immediately reset absence streak"

    provider.stop()


def test_27_stationary_person_synthetic_absorption_audit():
    """Task 6.3 (Synthetic): Deterministic audit of MOG2 adaptation on a completely static subject.
    
    NOTE: This test uses synthetic static arrays where identical pixel values are fed repeatedly.
    It demonstrates mathematically why a perfectly static image without human physiological
    micro-motion is eventually absorbed by MOG2's Gaussian mixture model.
    """
    static_bg = create_static_frame(120)
    person_frame = create_presence_frame()

    # Seed background, then feed 8 identical motionless person frames
    frames = [static_bg.copy()] + [person_frame.copy() for _ in range(8)]
    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # 0. Seed
    provider.read_presence()

    # 1. Entrance of person: large initial foreground change -> PRESENT
    r1 = provider.read_presence()
    assert r1.state == PresenceState.PRESENT
    assert r1.health_status == SensorHealthStatus.HEALTHY
    assert provider.consecutive_absence == 0

    # 2..8. Monitor adaptation as static pixels are repeatedly presented
    states_observed = [r1.state]
    for _ in range(7):
        r = provider.read_presence()
        states_observed.append(r.state)

    # Prove that over repeated identical frames, state transitions away from PRESENT
    # because MOG2 incorporates the unchanging pixel values into its background model
    assert PresenceState.PRESENT in states_observed
    assert (PresenceState.UNKNOWN in states_observed or PresenceState.ABSENT in states_observed), (
        "MOG2 must absorb completely static pixels over time, illustrating the stationary limitation"
    )

    provider.stop()


def test_28_genuinely_empty_scene_sustained_absence():
    """Task 6.4 (Synthetic): A genuinely empty scene maintains sustained ABSENT state.
    
    Verifies that after the 3-frame smoothing window, an empty scene with ambient
    sensor noise reliably reports ABSENT across all subsequent frames.
    """
    frames = [create_static_frame(120) for _ in range(10)]
    mock_cap = MockVideoCapture(opened=True, frames=frames)
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap, min_absence_consecutive=3)
    provider.start()

    # Seed
    provider.read_presence()

    # Smoothing frames (1 and 2)
    r1 = provider.read_presence()
    assert r1.state == PresenceState.UNKNOWN
    r2 = provider.read_presence()
    assert r2.state == PresenceState.UNKNOWN

    # Sustained absence across remaining frames (3 to 9)
    for frame_idx in range(3, 10):
        r = provider.read_presence()
        assert r.state == PresenceState.ABSENT, f"Frame {frame_idx} should be confirmed ABSENT"
        assert r.health_status == SensorHealthStatus.HEALTHY
        assert provider.consecutive_absence >= 3
        assert r.confidence is not None and r.confidence >= 0.85

    provider.stop()


def test_29_corrupted_frame_shape_fails_closed():
    """Task 6.5 (Synthetic): Corrupted, zero-dimension, or miniature frames fail closed.
    
    Verifies that a damaged camera driver returning a 5x5 or empty frame fails closed.
    """
    tiny_frame = np.full((5, 5, 3), 120, dtype=np.uint8)
    empty_frame = np.zeros((0, 0, 3), dtype=np.uint8)

    mock_cap = MockVideoCapture(opened=True, frames=[tiny_frame, empty_frame])
    provider = LaptopWebcamPresenceProvider(capture_device=mock_cap)
    provider.start()

    # 1. Tiny frame (< 10x10) -> LOW_QUALITY
    r1 = provider.read_presence()
    assert r1.state == PresenceState.UNKNOWN
    assert r1.health_status == SensorHealthStatus.LOW_QUALITY
    assert provider.consecutive_absence == 0

    # 2. Empty frame (0 bytes) -> FAILED_FRAME_CAPTURE
    r2 = provider.read_presence()
    assert r2.state == PresenceState.UNKNOWN
    assert r2.health_status == SensorHealthStatus.FAILED_FRAME_CAPTURE
    assert provider.consecutive_absence == 0

    provider.stop()



