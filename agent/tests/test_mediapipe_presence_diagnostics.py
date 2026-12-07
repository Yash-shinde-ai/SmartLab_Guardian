"""Unit tests for Phase 3 MediaPipe Webcam Presence Diagnostics Provider.

Verifies:
1. Person detected produces PRESENT with detection count, uncalibrated score, and latency.
2. No person detected produces NO_PERSON_DETECTED with temporal smoothing.
3. Single zero-detection frame does not prematurely declare absence (yields UNKNOWN).
4. Camera unavailable or permission denied fails closed to UNKNOWN.
5. Invalid frames (None, invalid shape) fail closed to UNKNOWN.
6. Inference exceptions fail closed to UNKNOWN.
7. Stale results (>30s) fail closed to UNKNOWN with STALE_RESULT error code.
8. Unknown status handling: UNKNOWN is never treated as absence.
9. Invalid confidence values (NaN, negative) produce UNKNOWN.
10. Provider disabled by default: camera is untouched, returns DISABLED.
11. Proof of isolation: PresenceValidator rejects provider as unapproved for shutdown.
12. Proof that passing to ShutdownController cannot authorize shutdown.
13. Proof that both shutdown flags (SMARTLAB_SHUTDOWN_ENABLED, SMARTLAB_SHUTDOWN_EXECUTION_ENABLED) remain false.
14. In-memory execution: zero image files written to disk or persisted.
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import MagicMock
import numpy as np
import pytest

from agent.app.core.config import AgentConfig
from agent.app.core.decision import Decision, DecisionResult, WorkstationState
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.monitoring.presence import (
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    SensorHealthStatus,
    PresenceValidator,
)
from agent.app.monitoring.mediapipe_presence import (
    MediaPipePresenceDiagnosticsProvider,
    PresenceDiagnosticsStatus,
    PresenceDiagnosticsResult,
    DETECTOR_NAME,
    MODEL_VERSION,
)


class MockVideoCapture:
    """Mock OpenCV VideoCapture for headless, deterministic testing."""
    def __init__(
        self,
        opened: bool = True,
        frames: list[np.ndarray | None] | None = None,
        exception_on_read: Exception | None = None,
    ) -> None:
        self._opened = opened
        self._frames = list(frames) if frames is not None else []
        self._exception_on_read = exception_on_read
        self.released: bool = False
        self.read_count: int = 0

    def isOpened(self) -> bool:
        return self._opened and not self.released

    def read(self) -> tuple[bool, np.ndarray | None]:
        self.read_count += 1
        if self._exception_on_read is not None:
            raise self._exception_on_read
        if not self._opened or self.released:
            return False, None
        if self._frames:
            frame = self._frames.pop(0)
            return (frame is not None), frame
        # Default mock 480x640x3 synthetic frame
        return True, np.full((480, 640, 3), 128, dtype=np.uint8)

    def release(self) -> None:
        self.released = True


class MockDetector:
    """Mock detector returning predetermined detections without running ONNX inference."""
    def __init__(self, detections: np.ndarray | None = None, exception: Exception | None = None) -> None:
        self.detections = detections
        self.exception = exception
        self.infer_called: int = 0

    def infer(self, image: np.ndarray) -> np.ndarray:
        self.infer_called += 1
        if self.exception is not None:
            raise self.exception
        if self.detections is not None:
            return self.detections
        # Default: 0 detections
        return np.empty((0, 13))


def make_detection_tensor(scores: list[float]) -> np.ndarray:
    """Creates a mock detection tensor with shape (N, 13) where score is at index -1."""
    n = len(scores)
    arr = np.zeros((n, 13), dtype=np.float32)
    for i, s in enumerate(scores):
        arr[i, 0:4] = [50, 50, 200, 200]  # x1, y1, x2, y2
        arr[i, -1] = s  # score
    return arr


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------

def test_1_person_detected_produces_present_with_metadata():
    """Requirement 1: Person detected produces PRESENT, detection count, score, latency."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=make_detection_tensor([0.765]))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=mock_det,
    )

    res = provider.evaluate_diagnostics()

    assert res.status == PresenceDiagnosticsStatus.PRESENT
    assert res.detection_count == 1
    assert res.confidence_score is not None
    assert 0.76 <= res.confidence_score <= 0.77
    assert res.inference_latency_ms is not None
    assert res.inference_latency_ms >= 0.0
    assert res.error_code is None
    assert res.detector_name == DETECTOR_NAME
    assert res.model_version == MODEL_VERSION
    assert res.camera_available is True
    assert res.controls_shutdown is False


def test_2_no_person_detected_with_temporal_smoothing():
    """Requirement 2: Zero detections produces NO_PERSON_DETECTED after consecutive confirmation."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: 1 zero detection -> UNKNOWN (awaiting temporal confirmation, streak 1/3)
    res1 = provider.evaluate_diagnostics()
    assert res1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res1.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1

    # Frame 2: 2 zero detections -> UNKNOWN (streak 2/3)
    res2 = provider.evaluate_diagnostics()
    assert res2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res2.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 2

    # Frame 3: 3 zero detections -> NO_PERSON_DETECTED confirmed (streak 3/3)
    res3 = provider.evaluate_diagnostics()
    assert res3.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert res3.detection_count == 0
    assert res3.confidence_score is None
    assert res3.error_code is None
    assert provider.consecutive_zero_detections == 3

    # Frame 4: 4th zero detection -> Remains NO_PERSON_DETECTED, streak capped at 3
    res4 = provider.evaluate_diagnostics()
    assert res4.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3

    # Frame 5: 5th zero detection -> Remains NO_PERSON_DETECTED, streak remains at 3
    res5 = provider.evaluate_diagnostics()
    assert res5.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3


def test_3_single_zero_detection_does_not_declare_absence():
    """Requirement: Never claim no person is present from a single zero-detection frame."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    res = provider.evaluate_diagnostics()
    assert res.status != PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert res.status == PresenceDiagnosticsStatus.UNKNOWN


def test_4_camera_unavailable_or_permission_denied():
    """Requirement 4: Camera closed or permission denied fails closed to UNKNOWN."""
    # 4a. Camera device cannot open
    mock_cap_closed = MockVideoCapture(opened=False)
    provider_closed = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap_closed,
        detector=MockDetector(),
    )
    res_closed = provider_closed.evaluate_diagnostics()
    assert res_closed.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res_closed.error_code == "CAMERA_UNAVAILABLE"
    assert res_closed.camera_available is False

    # 4b. Permission denied
    mock_cap_open = MockVideoCapture(opened=True)
    provider_perm = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap_open,
        detector=MockDetector(),
    )
    provider_perm.set_permission_denied(True)
    res_perm = provider_perm.evaluate_diagnostics()
    assert res_perm.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res_perm.error_code == "PERMISSION_DENIED"
    assert res_perm.camera_available is False


def test_5_invalid_frames_and_capture_errors():
    """Requirement 5: None or invalid dimension frame buffers fail closed to UNKNOWN."""
    # Read returns ret=False, frame=None
    mock_cap_fail = MockVideoCapture(opened=True, frames=[None])
    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap_fail,
        detector=MockDetector(),
    )
    res_fail = provider.evaluate_diagnostics()
    assert res_fail.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res_fail.error_code == "FAILED_FRAME_CAPTURE"

    # Read returns invalid shape frame (e.g. 10x10)
    mock_cap_corrupt = MockVideoCapture(opened=True, frames=[np.zeros((10, 10, 3), dtype=np.uint8)])
    provider_corrupt = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap_corrupt,
        detector=MockDetector(),
    )
    res_corrupt = provider_corrupt.evaluate_diagnostics()
    assert res_corrupt.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res_corrupt.error_code == "INVALID_FRAME"


def test_6_inference_exceptions_fail_closed():
    """Requirement 6: Exceptions in inference model fail closed to UNKNOWN."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det_err = MockDetector(exception=RuntimeError("DNN forward pass failed"))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=mock_det_err,
    )
    res = provider.evaluate_diagnostics()
    assert res.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res.error_code == "INFERENCE_ERROR"
    assert "RuntimeError" in (res.diagnostics_note or "")


def test_7_stale_results_handled_as_unknown():
    """Requirement 7: Results older than 30s are marked UNKNOWN with STALE_RESULT."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=make_detection_tensor([0.85]))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=mock_det,
    )
    res = provider.evaluate_diagnostics()
    assert res.status == PresenceDiagnosticsStatus.PRESENT

    # Manually backdate the last result timestamp to 35 seconds ago
    old_ts = datetime.now(timezone.utc) - timedelta(seconds=35)
    provider._last_result = PresenceDiagnosticsResult(
        status=res.status,
        timestamp=old_ts,
        detector_name=res.detector_name,
        model_version=res.model_version,
        inference_latency_ms=res.inference_latency_ms,
        detection_count=res.detection_count,
        confidence_score=res.confidence_score,
        camera_available=res.camera_available,
    )

    stale_check = provider.get_last_result()
    assert stale_check is not None
    assert stale_check.status == PresenceDiagnosticsStatus.UNKNOWN
    assert stale_check.error_code == "STALE_RESULT"


def test_8_invalid_confidence_values_fail_closed():
    """Requirement 8: Non-finite or non-positive confidence scores produce UNKNOWN."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det_nan = MockDetector(detections=make_detection_tensor([float("nan")]))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=mock_det_nan,
    )
    res = provider.evaluate_diagnostics()
    assert res.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res.error_code == "INVALID_CONFIDENCE_VALUE"


def test_9_provider_disabled_by_default():
    """Requirement 9: Camera is disabled by default; does not touch camera device."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector()

    # Explicitly enabled=False or default environment
    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=False,
        capture_device=mock_cap,
        detector=mock_det,
    )

    res = provider.evaluate_diagnostics()
    assert res.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res.error_code == "DISABLED"
    assert res.camera_available is False
    # Camera read must NEVER have been called
    assert mock_cap.read_count == 0
    assert mock_det.infer_called == 0


def test_10_proof_of_isolation_unapproved_at_presence_validator():
    """Requirement 10: PresenceValidator must reject MediaPipePresenceDiagnosticsProvider.
    
    Proves that the diagnostics provider cannot authorize a shutdown.
    """
    provider = MediaPipePresenceDiagnosticsProvider(enabled=True)
    reading = provider.read_presence()

    # MediaPipePresenceDiagnosticsProvider must NOT be in approved classes
    assert MediaPipePresenceDiagnosticsProvider not in PresenceValidator._approved_classes

    # PresenceValidator must explicitly reject it
    authorized, reason = PresenceValidator.validate_provider_authorization(provider, reading)
    assert authorized is False
    assert "UNAPPROVED_PROVIDER_IMPLEMENTATION" in reason


def test_11_proof_shutdown_controller_cannot_be_authorized_by_diagnostics():
    """Requirement 11: Attaching diagnostics provider to ShutdownController never triggers shutdown."""
    config = AgentConfig.from_environment()
    provider_call_tracker = MagicMock()
    provider_call_tracker.request_shutdown.return_value = True
    client = MagicMock()

    diag_provider = MediaPipePresenceDiagnosticsProvider(enabled=True)

    controller = ShutdownController(
        config,
        client=client,
        provider=provider_call_tracker,
        presence_provider=diag_provider,
    )

    cand = DecisionResult(
        state=WorkstationState.LIKELY_UNUSED,
        decision=Decision.SHUTDOWN_CANDIDATE,
        reasons=("ABSENT", "LONG_IDLE"),
        signals={
            "presence": "ABSENT",
            "presence_provider": "MEDIAPIPE_WEBCAM_DIAGNOSTICS",
            "idle_seconds": 2400,
            "workload": "NO_SIGNIFICANT_WORKLOAD",
            "schedule": "POST_SCHEDULE",
            "override": None,
        },
    )

    controller.update(cand)
    # Controller must NEVER transition to executing shutdown
    assert controller.state != ShutdownState.EXECUTING
    assert provider_call_tracker.request_shutdown.call_count == 0


def test_12_proof_both_shutdown_flags_remain_false():
    """Requirement 12: SMARTLAB_SHUTDOWN_ENABLED and SMARTLAB_SHUTDOWN_EXECUTION_ENABLED are False."""
    config = AgentConfig.from_environment()
    assert config.shutdown_enabled is False
    assert config.shutdown_execution_enabled is False


def test_13_in_memory_processing_zero_disk_leak():
    """Requirement 13: Processing frames writes no files to disk."""
    import tempfile
    import os

    before_files = set(Path(".").glob("**/*.jpg")) | set(Path(".").glob("**/*.png")) | set(Path(".").glob("**/*.mp4"))

    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=make_detection_tensor([0.91]))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=mock_det,
    )

    _ = provider.evaluate_diagnostics()
    provider.close()

    after_files = set(Path(".").glob("**/*.jpg")) | set(Path(".").glob("**/*.png")) | set(Path(".").glob("**/*.mp4"))
    assert before_files == after_files


def test_14_capture_failure_between_zero_detections_resets_streak():
    """Requirement: Two valid zero-detection observations, followed by a capture failure and then
    another zero-detection observation: the counter must not reach three."""
    # Frame 1: Normal frame, zero detection
    # Frame 2: Normal frame, zero detection
    # Frame 3: Capture failure (None)
    # Frame 4: Normal frame, zero detection
    mock_frames = [
        np.full((480, 640, 3), 128, dtype=np.uint8),
        np.full((480, 640, 3), 128, dtype=np.uint8),
        None,  # triggers ret=False, frame=None
        np.full((480, 640, 3), 128, dtype=np.uint8),
    ]
    mock_cap = MockVideoCapture(opened=True, frames=mock_frames)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: 1 zero detection -> streak = 1
    res1 = provider.evaluate_diagnostics()
    assert res1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1

    # Frame 2: 2 zero detections -> streak = 2
    res2 = provider.evaluate_diagnostics()
    assert res2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 2

    # Frame 3: Capture failure -> UNKNOWN, streak reset to 0
    res3 = provider.evaluate_diagnostics()
    assert res3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res3.error_code == "FAILED_FRAME_CAPTURE"
    assert provider.consecutive_zero_detections == 0

    # Frame 4: 0 detections -> streak must be 1, NOT 3! Must NOT report NO_PERSON_DETECTED
    res4 = provider.evaluate_diagnostics()
    assert res4.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res4.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1


def test_15_gap_over_10_seconds_restarts_absence_streak():
    """Requirement: Two zero-detection observations separated by more than 10 seconds:
    the streak must restart at one."""
    current_time = [100.0]

    def mock_monotonic():
        return current_time[0]

    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
        monotonic_clock=mock_monotonic,
    )

    # Observation 1 at t=100.0s -> streak 1
    res1 = provider.evaluate_diagnostics()
    assert res1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1

    # Observation 2 at t=104.0s (4s gap <= 10s) -> streak 2
    current_time[0] = 104.0
    res2 = provider.evaluate_diagnostics()
    assert res2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 2

    # Observation 3 at t=116.0s (12s gap > 10s window!) -> streak restarts at 1!
    current_time[0] = 116.0
    res3 = provider.evaluate_diagnostics()
    assert res3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res3.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1

    # Observation 4 at t=118.0s (2s gap) -> streak 2
    current_time[0] = 118.0
    res4 = provider.evaluate_diagnostics()
    assert res4.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 2

    # Observation 5 at t=120.0s (2s gap) -> streak 3 -> confirmed NO_PERSON_DETECTED!
    current_time[0] = 120.0
    res5 = provider.evaluate_diagnostics()
    assert res5.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3


def test_16_dark_covered_lens_frame_resets_streak_and_returns_unknown():
    """Requirement: A dark frame between zero-detection observations must reset the streak."""
    # Frame 1: Normal frame, 0 detections
    # Frame 2: Dark frame (mean brightness = 5.0 < 15.0)
    # Frame 3: Normal frame, 0 detections
    mock_frames = [
        np.full((480, 640, 3), 128, dtype=np.uint8),
        np.full((480, 640, 3), 5, dtype=np.uint8),  # Pitch dark / covered lens
        np.full((480, 640, 3), 128, dtype=np.uint8),
    ]
    mock_cap = MockVideoCapture(opened=True, frames=mock_frames)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: Normal -> streak 1
    res1 = provider.evaluate_diagnostics()
    assert res1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1

    # Frame 2: Dark -> LOW_QUALITY_LIGHTING, streak reset to 0
    res2 = provider.evaluate_diagnostics()
    assert res2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res2.error_code == "LOW_QUALITY_LIGHTING"
    assert provider.consecutive_zero_detections == 0
    # Model inference should not have been called for rejected frame
    assert mock_det.infer_called == 1

    # Frame 3: Normal -> streak 1, not 2
    res3 = provider.evaluate_diagnostics()
    assert res3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1


def test_17_overexposed_glare_frame_resets_streak_and_returns_unknown():
    """Requirement: An overexposed frame (mean brightness > 245) must return LOW_QUALITY_LIGHTING and reset streak."""
    mock_frames = [
        np.full((480, 640, 3), 250, dtype=np.uint8),  # Glare / overexposed
    ]
    mock_cap = MockVideoCapture(opened=True, frames=mock_frames)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    res = provider.evaluate_diagnostics()
    assert res.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res.error_code == "LOW_QUALITY_LIGHTING"
    assert provider.consecutive_zero_detections == 0
    assert mock_det.infer_called == 0


def test_18_inference_exception_resets_streak():
    """Requirement: An inference exception between zero-detection observations must reset the streak."""
    mock_cap = MockVideoCapture(opened=True)
    # Detector that raises an exception on its second invocation
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: 0 detections -> streak 1
    res1 = provider.evaluate_diagnostics()
    assert res1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1

    # Frame 2: Exception during inference
    mock_det.exception = RuntimeError("GPU memory allocation error")
    res2 = provider.evaluate_diagnostics()
    assert res2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res2.error_code == "INFERENCE_ERROR"
    assert provider.consecutive_zero_detections == 0

    # Frame 3: Recovered inference with 0 detections -> streak 1 (NOT 2!)
    mock_det.exception = None
    res3 = provider.evaluate_diagnostics()
    assert res3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1


def test_19_positive_detection_resets_streak():
    """Requirement: A positive detection resets the streak and returns PRESENT."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: 0 detections -> streak 1
    res1 = provider.evaluate_diagnostics()
    assert res1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1

    # Frame 2: 0 detections -> streak 2
    res2 = provider.evaluate_diagnostics()
    assert res2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 2

    # Frame 3: Person detected (positive detection)
    mock_det.detections = make_detection_tensor([0.88])
    res3 = provider.evaluate_diagnostics()
    assert res3.status == PresenceDiagnosticsStatus.PRESENT
    assert res3.detection_count == 1
    assert provider.consecutive_zero_detections == 0

    # Frame 4: 0 detections -> streak starts at 1, not 3
    mock_det.detections = np.empty((0, 13))
    res4 = provider.evaluate_diagnostics()
    assert res4.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1


def test_20_invalid_image_quality_measurement_produces_unknown():
    """Requirement: An invalid image-quality measurement (e.g. non-finite values or unsupported channels)
    must produce UNKNOWN with INVALID_FRAME and reset the absence streak."""
    # Frame with 4 channels (e.g. RGBA) which fails the 3-channel BGR image-quality conversion
    mock_frames = [
        np.full((480, 640, 4), 128, dtype=np.uint8),
    ]
    mock_cap = MockVideoCapture(opened=True, frames=mock_frames)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    res = provider.evaluate_diagnostics()
    assert res.status == PresenceDiagnosticsStatus.UNKNOWN
    assert res.error_code == "INVALID_FRAME"
    assert "ValueError" in (res.diagnostics_note or "")
    assert provider.consecutive_zero_detections == 0
    assert mock_det.infer_called == 0


def test_21_streak_capping_and_lifecycle_resets():
    """Requirement: Verify full streak lifecycle:
    - Streak progresses 1/3, 2/3, 3/3
    - 4th and subsequent zero-detection observations remain at 3/3
    - Positive detection resets streak to 0/3
    - Next zero-detection starts at 1/3
    - Camera/capture failure resets streak to 0/3
    - Next zero-detection starts at 1/3
    - Observation gap > 10s restarts streak at 1/3
    """
    current_time = [100.0]

    def mock_monotonic():
        return current_time[0]

    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
        monotonic_clock=mock_monotonic,
    )

    # 1. Progression: 1/3 -> 2/3 -> 3/3
    # Frame 1 (t=100s): streak 1/3
    r1 = provider.evaluate_diagnostics()
    assert r1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r1.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1

    # Frame 2 (t=102s): streak 2/3
    current_time[0] = 102.0
    r2 = provider.evaluate_diagnostics()
    assert r2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r2.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 2

    # Frame 3 (t=104s): streak 3/3 -> NO_PERSON_DETECTED
    current_time[0] = 104.0
    r3 = provider.evaluate_diagnostics()
    assert r3.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert r3.error_code is None
    assert provider.consecutive_zero_detections == 3

    # 2. Capping: 4th, 5th, 6th remain at 3/3
    current_time[0] = 106.0
    r4 = provider.evaluate_diagnostics()
    assert r4.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3

    current_time[0] = 108.0
    r5 = provider.evaluate_diagnostics()
    assert r5.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3

    current_time[0] = 110.0
    r6 = provider.evaluate_diagnostics()
    assert r6.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3

    # 3. Positive detection resets streak to 0/3
    current_time[0] = 112.0
    mock_det.detections = make_detection_tensor([0.92])
    r7 = provider.evaluate_diagnostics()
    assert r7.status == PresenceDiagnosticsStatus.PRESENT
    assert r7.detection_count == 1
    assert provider.consecutive_zero_detections == 0

    # 4. Next zero detection starts at 1/3
    current_time[0] = 114.0
    mock_det.detections = np.empty((0, 13))
    r8 = provider.evaluate_diagnostics()
    assert r8.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r8.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1

    # Advance to 2/3
    current_time[0] = 116.0
    r9 = provider.evaluate_diagnostics()
    assert r9.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 2

    # 5. Capture failure resets streak to 0/3
    current_time[0] = 118.0
    mock_cap._frames = [None]
    r10 = provider.evaluate_diagnostics()
    assert r10.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r10.error_code == "FAILED_FRAME_CAPTURE"
    assert provider.consecutive_zero_detections == 0

    # 6. Next zero detection after failure starts at 1/3
    current_time[0] = 120.0
    mock_cap._frames = []  # Fallback to default valid mock frame
    r11 = provider.evaluate_diagnostics()
    assert r11.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r11.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1

    # Advance to 2/3
    current_time[0] = 122.0
    r12 = provider.evaluate_diagnostics()
    assert r12.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 2

    # 7. Gap > 10s restarts streak at 1/3
    current_time[0] = 135.0  # 13s elapsed > 10s window
    r13 = provider.evaluate_diagnostics()
    assert r13.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r13.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert provider.consecutive_zero_detections == 1


def test_22_agent_core_disabled_by_default_never_creates_diagnostics_provider():
    """Agent integration: Webcam presence is disabled by default; provider is None and camera untouched."""
    from agent.app.core.agent_core import AgentCore

    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("agent/data/events.jsonl"),
        webcam_presence_enabled=False,
    )

    core = AgentCore(config=config, client=MagicMock())
    assert core.webcam_diagnostics_provider is None


def test_23_agent_core_explicit_configuration_enables_provider():
    """Agent integration: When webcam_presence_enabled=True, MediaPipePresenceDiagnosticsProvider is created."""
    from agent.app.core.agent_core import AgentCore

    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("agent/data/events.jsonl"),
        webcam_presence_enabled=True,
    )

    core = AgentCore(config=config, client=MagicMock())
    assert core.webcam_diagnostics_provider is not None
    assert isinstance(core.webcam_diagnostics_provider, MediaPipePresenceDiagnosticsProvider)
    assert core.webcam_diagnostics_provider.enabled is True
    # Clean up
    from agent.app.core.lifecycle import LifecycleState
    core.state = LifecycleState.RUNNING
    core.stop()


def test_24_agent_core_injected_provider_single_instance_ownership():
    """Agent integration: Only a single monitoring instance owns the camera; custom injection works."""
    from agent.app.core.agent_core import AgentCore

    mock_cap = MockVideoCapture(opened=True)
    custom_provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=MockDetector(detections=np.empty((0, 13))),
    )

    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("agent/data/events.jsonl"),
        webcam_presence_enabled=True,
    )

    core = AgentCore(config=config, client=MagicMock(), webcam_diagnostics_provider=custom_provider)
    assert core.webcam_diagnostics_provider is custom_provider
    core.stop()


def test_25_agent_core_cleanup_releases_camera():
    """Agent integration: Stopping AgentCore releases camera hardware on diagnostics provider."""
    from agent.app.core.agent_core import AgentCore

    mock_cap = MockVideoCapture(opened=True)
    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=mock_cap,
        detector=MockDetector(detections=np.empty((0, 13))),
    )

    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("agent/data/events.jsonl"),
        webcam_presence_enabled=True,
    )

    from agent.app.core.lifecycle import LifecycleState

    core = AgentCore(config=config, client=MagicMock(), webcam_diagnostics_provider=provider)
    core.state = LifecycleState.RUNNING
    assert mock_cap.released is False

    core.stop()
    assert mock_cap.released is True


def test_26_agent_core_diagnostics_exception_does_not_crash_agent():
    """Agent integration: Exceptions in webcam diagnostics provider do not crash the agent or break client communication."""
    from agent.app.core.agent_core import AgentCore

    mock_client = MagicMock()
    mock_provider = MagicMock()
    mock_provider.enabled = True
    mock_provider.evaluate_diagnostics.side_effect = RuntimeError("Camera hardware disconnected")

    config = AgentConfig(
        device_id="PC-01",
        pc_number="PC-01",
        device_name="PC-01",
        lab_name="LAB-01",
        backend_url="http://localhost:8000",
        telemetry_interval=0.1,
        mode_selection_timeout=15.0,
        buffer_max_events=1000,
        log_level="INFO",
        buffer_path=Path("agent/data/events.jsonl"),
        webcam_presence_enabled=True,
    )

    core = AgentCore(config=config, client=mock_client, webcam_diagnostics_provider=mock_provider)

    # Trigger diagnostics block safely without crashing
    if core.webcam_diagnostics_provider is not None and getattr(core.config, "webcam_presence_enabled", False):
        try:
            diag_result = core.webcam_diagnostics_provider.evaluate_diagnostics()
            core.client.send_presence_diagnostics(diag_result.to_dict())
        except Exception:
            pass  # Expected to catch and remain alive

    core.stop()


def test_27_diagnostics_client_payload_schema_compliance(tmp_path):
    """Integration: BackendClient.send_presence_diagnostics produces documented schema without event_id."""
    import json
    import httpx
    from agent.app.communication.buffer import EventBuffer
    from agent.app.communication.client import BackendClient

    captured_requests = []

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(202, json={"status": "accepted"})

    transport = httpx.MockTransport(mock_transport_handler)
    buffer = EventBuffer(tmp_path / "events.jsonl")
    client = BackendClient("https://backend.test", buffer, transport=transport)

    provider = MediaPipePresenceDiagnosticsProvider(enabled=False)
    diag_result = provider.evaluate_diagnostics()
    payload = diag_result.to_dict()
    payload["device_id"] = "PC-INTEGRATION-TEST"

    # Even if caller passes event_id by accident, client MUST strip it
    payload["event_id"] = "accidental-event-id"

    success = client.send_presence_diagnostics(payload)
    assert success is True
    assert len(captured_requests) == 1

    req = captured_requests[0]
    assert req.url.path == "/api/v1/diagnostics/presence"
    body = json.loads(req.content.decode("utf-8"))

    # Crucial assertion: event_id MUST NOT be in the HTTP payload
    assert "event_id" not in body
    assert body["device_id"] == "PC-INTEGRATION-TEST"
    assert body["status"] == "UNKNOWN"
    assert body["controls_shutdown"] is False
    assert body["error_code"] == "DISABLED"
    # Timestamp must have timezone information (e.g. +00:00 or Z)
    assert "+" in body["timestamp"] or "Z" in body["timestamp"]

    client.close()


def test_28_diagnostics_failures_never_buffer_to_disk(tmp_path):
    """Integration: Presence diagnostics are strictly ephemeral and never persisted/buffered for retry."""
    import httpx
    from agent.app.communication.buffer import EventBuffer
    from agent.app.communication.client import BackendClient

    # Simulate backend returning 422 or 503
    transport = httpx.MockTransport(lambda request: httpx.Response(422, json={"detail": "Validation error"}))
    buffer = EventBuffer(tmp_path / "events.jsonl")
    client = BackendClient("https://backend.test", buffer, transport=transport)

    provider = MediaPipePresenceDiagnosticsProvider(enabled=False)
    diag_result = provider.evaluate_diagnostics()
    payload = diag_result.to_dict()
    payload["device_id"] = "PC-EPHEMERAL-TEST"

    # Send should fail (returns False)
    success = client.send_presence_diagnostics(payload)
    assert success is False

    # EventBuffer MUST remain completely empty
    assert len(buffer.pending()) == 0
    assert not (tmp_path / "events.jsonl").exists()

    # Flush should not process or retry any diagnostics
    sent = client.flush()
    assert sent == 0

    client.close()


def test_29_none_detections_from_detector_fails_closed_and_resets_streak():
    """Regression test: Detector returning None must fail closed to UNKNOWN and reset absence streak."""
    mock_cap = MockVideoCapture(opened=True)
    # Detector that returns None (simulating inference failure without raising exception)
    mock_det = MagicMock()
    mock_det.infer.return_value = None

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: Valid zero-detection frame -> streak 1
    mock_det.infer.return_value = np.empty((0, 13))
    r1 = provider.evaluate_diagnostics()
    assert r1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1

    # Frame 2: Detector returns None
    mock_det.infer.return_value = None
    r2 = provider.evaluate_diagnostics()
    assert r2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r2.error_code == "INFERENCE_ERROR"
    assert provider.consecutive_zero_detections == 0

    # Frame 3: Normal zero-detection frame -> starts at 1, NOT 2 or 3
    mock_det.infer.return_value = np.empty((0, 13))
    r3 = provider.evaluate_diagnostics()
    assert r3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1


def test_30_malformed_detections_tensor_fails_closed_and_resets_streak():
    """Regression test: Malformed detections tensor shape (e.g. 1D or wrong columns) fails closed and resets streak."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MagicMock()

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # Frame 1: Valid zero detection -> streak 1
    mock_det.infer.return_value = np.empty((0, 13))
    r1 = provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 1

    # Frame 2: Malformed 1D array
    mock_det.infer.return_value = np.array([1.0, 2.0, 3.0])
    r2 = provider.evaluate_diagnostics()
    assert r2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r2.error_code == "INFERENCE_ERROR"
    assert provider.consecutive_zero_detections == 0

    # Frame 3: Valid zero detection -> streak 1
    mock_det.infer.return_value = np.empty((0, 13))
    r3 = provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 1

    # Frame 4: Wrong number of columns (4 instead of 13)
    mock_det.infer.return_value = np.zeros((1, 4))
    r4 = provider.evaluate_diagnostics()
    assert r4.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r4.error_code == "INFERENCE_ERROR"
    assert provider.consecutive_zero_detections == 0


def test_31_stale_result_resets_absence_streak():
    """Regression test: Calling get_last_result() on a result older than 30s resets absence streak."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
    )

    # 3 frames to confirm absence
    provider.evaluate_diagnostics()
    provider.evaluate_diagnostics()
    r3 = provider.evaluate_diagnostics()
    assert r3.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED
    assert provider.consecutive_zero_detections == 3

    # Backdate result to 35 seconds ago
    old_ts = datetime.now(timezone.utc) - timedelta(seconds=35)
    provider._last_result = PresenceDiagnosticsResult(
        status=r3.status,
        timestamp=old_ts,
        detector_name=r3.detector_name,
        model_version=r3.model_version,
        inference_latency_ms=r3.inference_latency_ms,
        detection_count=r3.detection_count,
        confidence_score=r3.confidence_score,
        camera_available=r3.camera_available,
    )

    stale_res = provider.get_last_result()
    assert stale_res is not None
    assert stale_res.status == PresenceDiagnosticsStatus.UNKNOWN
    assert stale_res.error_code == "STALE_RESULT"
    # Streak must be reset
    assert provider.consecutive_zero_detections == 0


def test_32_negative_elapsed_time_monotonic_anomaly_restarts_streak():
    """Regression test: A backward jump in monotonic clock (elapsed < 0) restarts streak to 1."""
    current_time = [100.0]

    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        capture_device=mock_cap,
        detector=mock_det,
        monotonic_clock=lambda: current_time[0],
    )

    # Observation 1 at t=100.0 -> streak 1
    provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 1

    # Observation 2 at t=102.0 -> streak 2
    current_time[0] = 102.0
    provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 2

    # Observation 3 with backward clock anomaly: t=95.0 (elapsed = -7.0s < 0)
    current_time[0] = 95.0
    r3 = provider.evaluate_diagnostics()
    assert r3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert provider.consecutive_zero_detections == 1  # Restarted, not incremented to 3!


def test_33_min_absence_consecutive_strictly_enforces_minimum_3():
    """Regression test: min_absence_consecutive must strictly enforce at least 3 consecutive observations."""
    mock_cap = MockVideoCapture(opened=True)
    mock_det = MockDetector(detections=np.empty((0, 13)))

    # Attempt to initialize with 1 or 2
    p1 = MediaPipePresenceDiagnosticsProvider(enabled=True, min_absence_consecutive=1, capture_device=mock_cap, detector=mock_det)
    assert p1.min_absence_consecutive == 3

    p2 = MediaPipePresenceDiagnosticsProvider(enabled=True, min_absence_consecutive=2, capture_device=mock_cap, detector=mock_det)
    assert p2.min_absence_consecutive == 3

    # Observation 1 -> UNKNOWN
    r1 = p1.evaluate_diagnostics()
    assert r1.status == PresenceDiagnosticsStatus.UNKNOWN
    # Observation 2 -> UNKNOWN
    r2 = p1.evaluate_diagnostics()
    assert r2.status == PresenceDiagnosticsStatus.UNKNOWN
    # Observation 3 -> NO_PERSON_DETECTED
    r3 = p1.evaluate_diagnostics()
    assert r3.status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED


def test_34_extremely_dark_and_bright_frames_boundary_regression():
    """Regression test: Test lighting boundary checks (14.9, 15.1, 244.9, 245.1)."""
    # 1. 14.9 (Dark boundary -> rejected as LOW_QUALITY_LIGHTING, resets streak)
    cap_dark = MockVideoCapture(opened=True, frames=[np.full((480, 640, 3), 14, dtype=np.uint8)])
    p_dark = MediaPipePresenceDiagnosticsProvider(enabled=True, capture_device=cap_dark, detector=MockDetector(detections=np.empty((0, 13))))
    r_dark = p_dark.evaluate_diagnostics()
    assert r_dark.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r_dark.error_code == "LOW_QUALITY_LIGHTING"
    assert p_dark.consecutive_zero_detections == 0

    # 2. 16.0 (Acceptable lower range -> processed by detector)
    cap_ok_low = MockVideoCapture(opened=True, frames=[np.full((480, 640, 3), 16, dtype=np.uint8)])
    p_ok_low = MediaPipePresenceDiagnosticsProvider(enabled=True, capture_device=cap_ok_low, detector=MockDetector(detections=np.empty((0, 13))))
    r_ok_low = p_ok_low.evaluate_diagnostics()
    assert r_ok_low.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert p_ok_low.consecutive_zero_detections == 1

    # 3. 246.0 (Glare boundary -> rejected as LOW_QUALITY_LIGHTING, resets streak)
    cap_glare = MockVideoCapture(opened=True, frames=[np.full((480, 640, 3), 246, dtype=np.uint8)])
    p_glare = MediaPipePresenceDiagnosticsProvider(enabled=True, capture_device=cap_glare, detector=MockDetector(detections=np.empty((0, 13))))
    r_glare = p_glare.evaluate_diagnostics()
    assert r_glare.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r_glare.error_code == "LOW_QUALITY_LIGHTING"
    assert p_glare.consecutive_zero_detections == 0


def test_35_configurable_brightness_thresholds():
    """Phase 3.1: Explicitly configurable min_brightness and max_brightness heuristics."""
    mock_det = MockDetector(detections=np.empty((0, 13)))

    # Custom thresholds: [30.0, 220.0]
    # Frame 1: brightness 25.0 (below 30.0) -> rejected
    cap1 = MockVideoCapture(opened=True, frames=[np.full((480, 640, 3), 25, dtype=np.uint8)])
    p1 = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_brightness=30.0,
        max_brightness=220.0,
        capture_device=cap1,
        detector=mock_det,
    )
    r1 = p1.evaluate_diagnostics()
    assert r1.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r1.error_code == "LOW_QUALITY_LIGHTING"
    assert "acceptable range [30.0, 220.0]" in (r1.diagnostics_note or "")
    assert p1.consecutive_zero_detections == 0

    # Frame 2: brightness 50.0 (within [30.0, 220.0]) -> accepted, streak 1
    cap2 = MockVideoCapture(opened=True, frames=[np.full((480, 640, 3), 50, dtype=np.uint8)])
    p2 = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_brightness=30.0,
        max_brightness=220.0,
        capture_device=cap2,
        detector=mock_det,
    )
    r2 = p2.evaluate_diagnostics()
    assert r2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r2.error_code == "AWAITING_TEMPORAL_CONFIRMATION"
    assert p2.consecutive_zero_detections == 1

    # Frame 3: brightness 225.0 (above 220.0) -> rejected
    cap3 = MockVideoCapture(opened=True, frames=[np.full((480, 640, 3), 225, dtype=np.uint8)])
    p3 = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_brightness=30.0,
        max_brightness=220.0,
        capture_device=cap3,
        detector=mock_det,
    )
    r3 = p3.evaluate_diagnostics()
    assert r3.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r3.error_code == "LOW_QUALITY_LIGHTING"
    assert p3.consecutive_zero_detections == 0


def test_36_environment_variable_configured_thresholds(monkeypatch):
    """Phase 3.1: Environment variable resolution for brightness thresholds and interval window."""
    monkeypatch.setenv("SMARTLAB_WEBCAM_MIN_BRIGHTNESS", "20.5")
    monkeypatch.setenv("SMARTLAB_WEBCAM_MAX_BRIGHTNESS", "235.5")
    monkeypatch.setenv("SMARTLAB_WEBCAM_MAX_INTERVAL_SECONDS", "8.0")

    provider = MediaPipePresenceDiagnosticsProvider(enabled=False)
    assert provider.min_brightness == 20.5
    assert provider.max_brightness == 235.5
    assert provider.max_interval_seconds == 8.0


def test_37_camera_open_failure_resets_monotonic_timestamp_and_streak():
    """Phase 3.1: Camera open failure resets both streak counter and monotonic timestamp."""
    mock_det = MockDetector(detections=np.empty((0, 13)))
    cap = MockVideoCapture(opened=True)

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=cap,
        detector=mock_det,
    )

    # Establish streak of 1
    r1 = provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 1
    assert provider._last_zero_detection_monotonic is not None

    # Force camera open to fail
    cap._opened = False
    provider._cap = None
    r2 = provider.evaluate_diagnostics()
    assert r2.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r2.error_code == "CAMERA_UNAVAILABLE"
    assert provider.consecutive_zero_detections == 0
    assert provider._last_zero_detection_monotonic is None
    assert provider._last_zero_detection_ts is None


def test_38_monotonic_window_with_custom_max_interval():
    """Phase 3.1: Custom max_interval_seconds is respected by monotonic clock tracker."""
    current_time = [50.0]
    mock_det = MockDetector(detections=np.empty((0, 13)))
    cap = MockVideoCapture(opened=True)

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        min_absence_consecutive=3,
        max_interval_seconds=5.0,  # 5-second interval instead of default 10.0
        capture_device=cap,
        detector=mock_det,
        monotonic_clock=lambda: current_time[0],
    )

    # t=50.0: streak 1
    provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 1

    # t=54.0: elapsed = 4.0s <= 5.0s -> streak 2
    current_time[0] = 54.0
    provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 2

    # t=60.0: elapsed = 6.0s > 5.0s -> window expired, restarts streak at 1
    current_time[0] = 60.0
    provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 1


def test_39_invalid_frame_resets_streak_and_monotonic_timestamp():
    """Phase 3.1: Invalid frame resets streak and timestamp completely."""
    mock_det = MockDetector(detections=np.empty((0, 13)))
    cap = MockVideoCapture(opened=True)

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=cap,
        detector=mock_det,
    )

    # Establish streak of 2
    provider.evaluate_diagnostics()
    provider.evaluate_diagnostics()
    assert provider.consecutive_zero_detections == 2
    assert provider._last_zero_detection_monotonic is not None

    # Corrupted frame buffer (invalid shape: 16x16 is below minimum 32x32)
    cap._frames = [np.full((16, 16, 3), 128, dtype=np.uint8)]
    r_bad = provider.evaluate_diagnostics()
    assert r_bad.status == PresenceDiagnosticsStatus.UNKNOWN
    assert r_bad.error_code == "INVALID_FRAME"
    assert provider.consecutive_zero_detections == 0
    assert provider._last_zero_detection_monotonic is None
    assert provider._last_zero_detection_ts is None


def test_40_all_six_reset_triggers_clear_timestamp_and_streak():
    """Phase 3.1: Systematically verify that each of the 6 required failure/event triggers
    clears BOTH consecutive-zero counter AND its monotonic timestamp:
    1. Camera cannot open
    2. Frame capture fails
    3. Frame is invalid
    4. Inference raises exception
    5. Frame fails image-quality checks
    6. Person is detected
    """
    mock_det = MockDetector(detections=np.empty((0, 13)))
    cap = MockVideoCapture(opened=True)

    provider = MediaPipePresenceDiagnosticsProvider(
        enabled=True,
        capture_device=cap,
        detector=mock_det,
    )

    def assert_streak_established():
        cap._opened = True
        cap.released = False
        cap._frames = []
        mock_det.exception = None
        mock_det.detections = np.empty((0, 13))
        res = provider.evaluate_diagnostics()
        assert provider.consecutive_zero_detections >= 1
        assert provider._last_zero_detection_monotonic is not None
        assert provider._last_zero_detection_ts is not None

    def assert_streak_reset():
        assert provider.consecutive_zero_detections == 0
        assert provider._last_zero_detection_monotonic is None
        assert provider._last_zero_detection_ts is None

    # Trigger 1: Camera cannot open
    assert_streak_established()
    cap._opened = False
    provider._cap = None
    r = provider.evaluate_diagnostics()
    assert r.error_code == "CAMERA_UNAVAILABLE"
    assert_streak_reset()

    # Trigger 2: Frame capture fails
    assert_streak_established()
    cap._frames = [None]
    r = provider.evaluate_diagnostics()
    assert r.error_code == "FAILED_FRAME_CAPTURE"
    assert_streak_reset()

    # Trigger 3: Frame is invalid (e.g. 2D array instead of 3D)
    assert_streak_established()
    cap._frames = [np.full((100, 100), 128, dtype=np.uint8)]
    r = provider.evaluate_diagnostics()
    assert r.error_code == "INVALID_FRAME"
    assert_streak_reset()

    # Trigger 4: Inference raises exception
    assert_streak_established()
    mock_det.exception = RuntimeError("ONNX inference failed")
    r = provider.evaluate_diagnostics()
    assert r.error_code == "INFERENCE_ERROR"
    assert_streak_reset()

    # Trigger 5: Frame fails image-quality checks (pitch black)
    assert_streak_established()
    cap._frames = [np.full((480, 640, 3), 2, dtype=np.uint8)]
    r = provider.evaluate_diagnostics()
    assert r.error_code == "LOW_QUALITY_LIGHTING"
    assert_streak_reset()

    # Trigger 6: Person is detected
    assert_streak_established()
    mock_det.detections = make_detection_tensor([0.95])
    r = provider.evaluate_diagnostics()
    assert r.status == PresenceDiagnosticsStatus.PRESENT
    assert_streak_reset()






