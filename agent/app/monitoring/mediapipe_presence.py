"""Isolated MediaPipe Person-Detection Presence Diagnostics Provider.

SmartLab Guardian - Phase 3: Diagnostics-Only Presence Evaluation.

SAFETY & PRIVACY CONSTRAINTS:
1. Diagnostics-only: Output is strictly for evaluating detection behavior and reliability.
   Never connected to or consumed by ShutdownController or DecisionEngine.
2. Fail-closed: Camera errors, permission denials, invalid frames, inference exceptions,
   or stale results must yield UNKNOWN. UNKNOWN is never treated as absence.
3. Disabled by default: Camera device is never accessed unless explicitly enabled.
4. Ephemeral & In-Memory: Frames are processed strictly in-memory and immediately discarded.
   No images or video are ever saved to disk, logged, or transmitted over network.
5. No Biometrics: Zero facial recognition, zero embeddings, zero student identification.
6. Image Quality Heuristics: Configurable mean brightness checks (< min_brightness or > max_brightness)
   are conservative heuristics for detecting extreme lighting (pitch-black, covered lenses, glare).
   They are documented heuristics, not scientifically validated guarantees.
   Rejected frames strictly yield UNKNOWN and reset absence streaks.
7. Monotonic Timing & Streak Hardening: At least 3 valid observations required within 10s intervals.
   Any camera failure, capture failure, invalid frame, inference error, lighting rejection, or person
   detection unconditionally resets the consecutive zero-detection counter and monotonic timestamp.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from enum import StrEnum
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Optional, Tuple

import cv2
import numpy as np

from .presence import (
    BasePresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    SensorHealthStatus,
    now_utc,
)

logger = logging.getLogger("agent.monitoring.mediapipe_presence")

DEFAULT_MODEL_RELATIVE_PATH = Path("prototype/models/person_detection_mediapipe_2023mar.onnx")
DETECTOR_NAME = "MediaPipe BlazePose Person Detector"
MODEL_VERSION = "person_detection_mediapipe_2023mar.onnx (2023mar)"


class PresenceDiagnosticsStatus(StrEnum):
    PRESENT = "PRESENT"
    NO_PERSON_DETECTED = "NO_PERSON_DETECTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class PresenceDiagnosticsResult:
    """Standardized diagnostics result contract."""
    status: PresenceDiagnosticsStatus
    timestamp: datetime
    detector_name: str
    model_version: Optional[str]
    inference_latency_ms: Optional[float]
    detection_count: int
    confidence_score: Optional[float]  # Uncalibrated detector score, NOT a probability
    error_code: Optional[str] = None
    diagnostics_note: Optional[str] = None
    camera_available: bool = False
    controls_shutdown: bool = False  # Always False for safety

    def to_dict(self) -> dict[str, Any]:
        ts = self.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return {
            "status": self.status.value,
            "timestamp": ts.isoformat(),
            "detector_name": self.detector_name,
            "model_version": self.model_version,
            "inference_latency_ms": round(self.inference_latency_ms, 2) if self.inference_latency_ms is not None else None,
            "detection_count": self.detection_count,
            "confidence_score": round(self.confidence_score, 4) if self.confidence_score is not None else None,
            "error_code": self.error_code,
            "diagnostics_note": self.diagnostics_note,
            "camera_available": self.camera_available,
            "controls_shutdown": False,
        }


class MediaPipePresenceDiagnosticsProvider(BasePresenceProvider):
    """Diagnostics-only presence provider wrapping the MediaPipe person detector prototype.
    
    This provider is explicitly UNAPPROVED for shutdown authorization and operates
    solely to evaluate camera detection behavior under real laboratory conditions.
    """
    provider_name: str = "MEDIAPIPE_WEBCAM_DIAGNOSTICS"
    provider_type: PresenceProviderType = PresenceProviderType.WEBCAM
    is_real_sensor: bool = True  # Uses camera, but unapproved for shutdown

    def __init__(
        self,
        camera_index: Optional[int] = None,
        model_path: Optional[Path | str] = None,
        enabled: Optional[bool] = None,
        score_threshold: float = 0.5,
        nms_threshold: float = 0.3,
        min_absence_consecutive: int = 3,
        min_brightness: Optional[float] = None,
        max_brightness: Optional[float] = None,
        max_interval_seconds: Optional[float] = None,
        capture_device: Any = None,
        detector: Any = None,
        monotonic_clock: Optional[Callable[[], float]] = None,
    ) -> None:
        # 1. Camera enabled state (Disabled by default!)
        if enabled is not None:
            self.enabled = enabled
        else:
            self.enabled = os.getenv("SMARTLAB_WEBCAM_PRESENCE_ENABLED", "0").lower() in ("1", "true", "yes")

        # 2. Camera index
        if camera_index is not None:
            self.camera_index = camera_index
        else:
            try:
                self.camera_index = int(os.getenv("SMARTLAB_WEBCAM_INDEX", "0"))
            except ValueError:
                self.camera_index = 0

        # 3. Model path resolution
        if model_path is not None:
            self.model_path = Path(model_path)
        else:
            configured_path = os.getenv("SMARTLAB_MEDIAPIPE_MODEL_PATH")
            if configured_path:
                self.model_path = Path(configured_path)
            else:
                self.model_path = DEFAULT_MODEL_RELATIVE_PATH

        self.score_threshold = score_threshold
        self.nms_threshold = nms_threshold
        self.min_absence_consecutive = max(3, min_absence_consecutive)

        # 4. Image quality heuristic thresholds (configurable)
        # Conservative heuristics: dark rooms, covered lenses, or sensor glare/overexposure.
        # Not scientifically validated guarantees against all occlusion or adverse lighting.
        if min_brightness is not None:
            self.min_brightness = float(min_brightness)
        else:
            try:
                self.min_brightness = float(os.getenv("SMARTLAB_WEBCAM_MIN_BRIGHTNESS", "15.0"))
            except ValueError:
                self.min_brightness = 15.0

        if max_brightness is not None:
            self.max_brightness = float(max_brightness)
        else:
            try:
                self.max_brightness = float(os.getenv("SMARTLAB_WEBCAM_MAX_BRIGHTNESS", "245.0"))
            except ValueError:
                self.max_brightness = 245.0

        if max_interval_seconds is not None:
            self.max_interval_seconds = float(max_interval_seconds)
        else:
            try:
                self.max_interval_seconds = float(os.getenv("SMARTLAB_WEBCAM_MAX_INTERVAL_SECONDS", "10.0"))
            except ValueError:
                self.max_interval_seconds = 10.0

        # Injected or lazily initialized components
        self._custom_capture = capture_device
        self._custom_detector = detector
        self._monotonic_clock = monotonic_clock if monotonic_clock is not None else time.monotonic
        self._cap: Any = None
        self._detector: Any = None

        self._consecutive_zero_detections: int = 0
        self._last_zero_detection_monotonic: Optional[float] = None
        self._last_zero_detection_ts: Optional[datetime] = None
        self._permission_denied: bool = False
        self._last_result: Optional[PresenceDiagnosticsResult] = None
        self._lock = threading.RLock()

    def _reset_absence_streak(self) -> None:
        """Resets the consecutive-zero-detection counter and timestamp on failures, errors, or presence."""
        self._consecutive_zero_detections = 0
        self._last_zero_detection_monotonic = None
        self._last_zero_detection_ts = None

    @property
    def consecutive_zero_detections(self) -> int:
        with self._lock:
            return self._consecutive_zero_detections

    def set_permission_denied(self, denied: bool = True) -> None:
        """Sets simulated or OS-level camera permission denial."""
        with self._lock:
            self._permission_denied = denied
            if denied:
                self._reset_absence_streak()

    def is_camera_available(self) -> bool:
        """Checks if the camera device is currently open and accessible."""
        with self._lock:
            if not self.enabled or self._permission_denied:
                return False
            if self._cap is not None:
                try:
                    return bool(self._cap.isOpened())
                except Exception:
                    return False
            return False

    def _get_or_init_detector(self) -> Any:
        if self._custom_detector is not None:
            return self._custom_detector
        if self._detector is None:
            from prototype.mp_persondet import MPPersonDet
            if not self.model_path.exists():
                raise FileNotFoundError(f"MediaPipe model file not found at {self.model_path}")
            self._detector = MPPersonDet(
                modelPath=str(self.model_path),
                scoreThreshold=self.score_threshold,
                nmsThreshold=self.nms_threshold,
            )
        return self._detector

    def _open_camera(self) -> bool:
        if not self.enabled or self._permission_denied:
            return False
        if self._custom_capture is not None:
            self._cap = self._custom_capture
            return bool(self._cap.isOpened())
        if self._cap is None or not self._cap.isOpened():
            try:
                self._cap = cv2.VideoCapture(self.camera_index)
                return bool(self._cap.isOpened())
            except Exception as e:
                logger.warning(f"Failed to open camera device at index {self.camera_index}: {e}")
                self._cap = None
                return False
        return True

    def close(self) -> None:
        """Safely release the camera and clear memory."""
        with self._lock:
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception:
                    pass
                self._cap = None
            if self._custom_capture is not None and hasattr(self._custom_capture, "release"):
                try:
                    self._custom_capture.release()
                except Exception:
                    pass
            self._reset_absence_streak()

    def evaluate_diagnostics(self) -> PresenceDiagnosticsResult:
        """Evaluates presence strictly locally in memory and returns a standardized diagnostics result.
        
        Guarantees:
        - Frames are immediately freed and never saved to disk or logged.
        - Fails closed to UNKNOWN on any camera failure, permission denial, or invalid data.
        - Every failed, corrupted, or invalid observation breaks and resets the absence streak.
        - Three consecutive valid, timely zero-detection observations required before reporting NO_PERSON_DETECTED.
        - Zero-detection observations separated by more than 10 seconds reset the streak.
        - Note: Three consecutive observations provide temporal filtering against transient detector misses,
          not proof that a room is empty.
        """
        with self._lock:
            now = now_utc()

            # 1. Disabled check
            if not self.enabled:
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="DISABLED",
                    diagnostics_note="Webcam presence diagnostics is disabled by configuration (SMARTLAB_WEBCAM_PRESENCE_ENABLED=false).",
                    camera_available=False,
                )
                self._last_result = result
                return result

            # 2. Permission denied check
            if self._permission_denied:
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="PERMISSION_DENIED",
                    diagnostics_note="Camera access denied by operating system privacy settings or administrator policy.",
                    camera_available=False,
                )
                self._last_result = result
                return result

            # 3. Camera open check
            if not self._open_camera():
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="CAMERA_UNAVAILABLE",
                    diagnostics_note=f"Camera index {self.camera_index} is unavailable, in use by another application, or disconnected.",
                    camera_available=False,
                )
                self._last_result = result
                return result

            # 4. Frame capture
            try:
                ret, frame = self._cap.read()
            except Exception as e:
                logger.warning(f"Camera frame capture threw an exception: {e}")
                ret, frame = False, None

            if not ret or frame is None:
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="FAILED_FRAME_CAPTURE",
                    diagnostics_note="Camera device read() failed to return a valid frame buffer.",
                    camera_available=True,
                )
                self._last_result = result
                return result

            # 5. Frame validation (Dimensions, channels, numeric types)
            if (
                not isinstance(frame, np.ndarray)
                or frame.ndim != 3
                or frame.shape[0] < 32
                or frame.shape[1] < 32
                or not np.issubdtype(frame.dtype, np.number)
            ):
                if "frame" in locals():
                    del frame
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="INVALID_FRAME",
                    diagnostics_note="Captured frame buffer has invalid dimensions, data type, or corrupted structure.",
                    camera_available=True,
                )
                self._last_result = result
                return result

            # 5b. Frame image-quality validation (mean brightness heuristic)
            # Heuristic limitations:
            # Mean brightness checks (< 15.0 or > 245.0) provide a preliminary rejection of obvious
            # extreme lighting (pitch black / covered lens or severe glare). They do NOT reliably
            # detect all covered lenses, partial obstructions, translucent covers, or subtle poor-quality captures.
            try:
                if frame.shape[2] == 3:
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                elif frame.shape[2] == 1:
                    gray = frame[:, :, 0]
                else:
                    raise ValueError(f"Unsupported channel count: {frame.shape[2]}")
                mean_brightness = float(np.mean(gray))
                if not np.isfinite(mean_brightness):
                    raise ValueError("Calculated mean brightness is non-finite")
            except Exception as e:
                logger.warning(f"Image quality evaluation failed: {e}")
                if "frame" in locals():
                    del frame
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="INVALID_FRAME",
                    diagnostics_note=f"Frame conversion for image-quality check failed: {type(e).__name__}",
                    camera_available=True,
                )
                self._last_result = result
                return result

            if mean_brightness < self.min_brightness or mean_brightness > self.max_brightness:
                if "frame" in locals():
                    del frame
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="LOW_QUALITY_LIGHTING",
                    diagnostics_note=(
                        f"Frame rejected by image quality heuristic: mean brightness is {mean_brightness:.1f} "
                        f"(acceptable range [{self.min_brightness:.1f}, {self.max_brightness:.1f}]). "
                        f"Lighting may indicate a dark room, covered lens, or overexposure glare. "
                        f"Notice: This threshold is a conservative heuristic, not a scientifically validated guarantee."
                    ),
                    camera_available=True,
                )
                self._last_result = result
                return result

            # 6. Inference execution
            try:
                detector = self._get_or_init_detector()
                t0 = time.perf_counter()
                detections = detector.infer(frame)
                latency_ms = (time.perf_counter() - t0) * 1000.0
            except Exception as e:
                logger.warning(f"MediaPipe inference failed: {e}")
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=None,
                    detection_count=0,
                    confidence_score=None,
                    error_code="INFERENCE_ERROR",
                    diagnostics_note=f"Neural network inference threw an exception: {type(e).__name__}",
                    camera_available=True,
                )
                self._last_result = result
                return result
            finally:
                # Guarantee in-memory ephemeral discard
                if "frame" in locals():
                    del frame

            # 7. Evaluate detection outputs
            if (
                detections is None
                or not isinstance(detections, np.ndarray)
                or detections.ndim != 2
                or (detections.shape[0] > 0 and detections.shape[1] != 13)
            ):
                self._reset_absence_streak()
                result = PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=latency_ms,
                    detection_count=0,
                    confidence_score=None,
                    error_code="INFERENCE_ERROR",
                    diagnostics_note="Detector returned malformed, invalid, or None detections buffer.",
                    camera_available=True,
                )
                self._last_result = result
                return result

            count = len(detections)

            if count > 0:
                self._reset_absence_streak()
                # Extract highest detection score
                try:
                    scores = detections[:, -1]
                    valid_scores = [float(s) for s in scores if np.isfinite(s)]
                    max_score = float(max(valid_scores)) if valid_scores else None
                except Exception:
                    max_score = None

                # Invalid confidence value validation
                if max_score is None or max_score <= 0.0 or not np.isfinite(max_score):
                    status = PresenceDiagnosticsStatus.UNKNOWN
                    err = "INVALID_CONFIDENCE_VALUE"
                    note = "Detections returned non-finite or invalid confidence score."
                else:
                    status = PresenceDiagnosticsStatus.PRESENT
                    err = None
                    note = f"Person detected ({count} bounding box{'es' if count > 1 else ''}). Uncalibrated detector score: {max_score:0.2f}."

                result = PresenceDiagnosticsResult(
                    status=status,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=latency_ms,
                    detection_count=count,
                    confidence_score=max_score,
                    error_code=err,
                    diagnostics_note=note,
                    camera_available=True,
                )
            else:
                now_mono = self._monotonic_clock()
                max_interval = self.max_interval_seconds

                if self._last_zero_detection_monotonic is not None:
                    elapsed = now_mono - self._last_zero_detection_monotonic
                    if elapsed > max_interval or elapsed < 0.0:
                        # More than max_interval seconds passed between qualifying observations or clock anomaly: restart streak at 1
                        self._consecutive_zero_detections = 1
                    else:
                        self._consecutive_zero_detections = min(
                            self._consecutive_zero_detections + 1,
                            self.min_absence_consecutive,
                        )
                else:
                    self._consecutive_zero_detections = 1

                self._last_zero_detection_monotonic = now_mono
                self._last_zero_detection_ts = now

                # Temporal smoothing: single-frame absence must NOT immediately assert NO_PERSON_DETECTED.
                # Documented limitation: Three consecutive zero-detection observations provide temporal filtering
                # against single-frame detector dropouts; they do NOT prove that a room is empty.
                if self._consecutive_zero_detections >= self.min_absence_consecutive:
                    status = PresenceDiagnosticsStatus.NO_PERSON_DETECTED
                    note = (
                        f"No person detected for {self._consecutive_zero_detections} consecutive evaluations "
                        f"within a timely window (< {max_interval:.0f}s between observations). "
                        "Notice: Three observations provide temporal filtering against transient detector misses, "
                        "not proof that the room is empty."
                    )
                else:
                    status = PresenceDiagnosticsStatus.UNKNOWN
                    note = (
                        f"Zero detections observed in current frame ({self._consecutive_zero_detections}/{self.min_absence_consecutive} needed). "
                        "Status marked UNKNOWN to prevent single-frame flickering or premature absence assertion."
                    )

                result = PresenceDiagnosticsResult(
                    status=status,
                    timestamp=now,
                    detector_name=DETECTOR_NAME,
                    model_version=MODEL_VERSION,
                    inference_latency_ms=latency_ms,
                    detection_count=0,
                    confidence_score=None,
                    error_code=None if status == PresenceDiagnosticsStatus.NO_PERSON_DETECTED else "AWAITING_TEMPORAL_CONFIRMATION",
                    diagnostics_note=note,
                    camera_available=True,
                )

            self._last_result = result
            return result

    def get_last_result(self) -> Optional[PresenceDiagnosticsResult]:
        """Returns the most recent diagnostics result, checking for staleness (> 30s)."""
        with self._lock:
            if self._last_result is None:
                return None
            age = (now_utc() - self._last_result.timestamp).total_seconds()
            if age > 30.0:
                self._reset_absence_streak()
                # Stale results must yield UNKNOWN
                return PresenceDiagnosticsResult(
                    status=PresenceDiagnosticsStatus.UNKNOWN,
                    timestamp=self._last_result.timestamp,
                    detector_name=self._last_result.detector_name,
                    model_version=self._last_result.model_version,
                    inference_latency_ms=self._last_result.inference_latency_ms,
                    detection_count=self._last_result.detection_count,
                    confidence_score=self._last_result.confidence_score,
                    error_code="STALE_RESULT",
                    diagnostics_note=f"Previous result is stale ({int(age)}s old > 30s threshold).",
                    camera_available=self._last_result.camera_available,
                )
            return self._last_result

    # -----------------------------------------------------------------------
    # BasePresenceProvider compatibility (strictly fails closed for shutdown)
    # -----------------------------------------------------------------------
    def get_state(self) -> PresenceState:
        """Always UNKNOWN for shutdown safety."""
        return PresenceState.UNKNOWN

    def get_confidence(self) -> float | None:
        return None

    def get_health_status(self) -> SensorHealthStatus:
        """Explicitly UNKNOWN / DEGRADED to ensure safety gates block shutdown."""
        return SensorHealthStatus.UNKNOWN

    def read_presence(self) -> PresenceReading:
        """Returns a fail-closed UNKNOWN PresenceReading so shutdown cannot be authorized."""
        return PresenceReading(
            state=PresenceState.UNKNOWN,
            timestamp=now_utc(),
            confidence=None,
            provider_name=self.provider_name,
            provider_type=self.provider_type,
            health_status=SensorHealthStatus.UNKNOWN,
            is_real_sensor=True,
        )
