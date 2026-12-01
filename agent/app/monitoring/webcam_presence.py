"""Laptop Built-in Webcam Presence Provider for SmartLab Guardian.

Processes webcam frames strictly locally to detect human occupancy in front of the workstation.
Privacy, Reliability, and Safety Guarantees:
- Strictly local in-memory frame processing.
- No facial recognition, facial landmark detection, face matching, or student identification.
- Frames are immediately discarded after processing; no frames are stored on disk or in memory.
- No image or video data is ever saved, logged, or transmitted over the network.
- Camera errors, permission denials, dark/covered lenses, or uncertain detections fail closed to UNKNOWN.
- Conservative confidence scoring and temporal smoothing prevent single-frame flickering or premature absence assertions.
- Fully registered with PresenceValidator as an approved physical provider class.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
import threading
from typing import Any, Optional

import cv2
import numpy as np

from .presence import (
    BasePresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    SensorHealthStatus,
    PresenceValidator,
    now_utc,
)

logger = logging.getLogger("agent.monitoring.webcam")


class LaptopWebcamPresenceProvider(BasePresenceProvider):
    """Presence provider utilizing the laptop's built-in webcam.
    
    Adheres strictly to zero-retention, privacy-safe, fail-closed principles.
    """
    provider_name: str = "LAPTOP_WEBCAM"
    provider_type: PresenceProviderType = PresenceProviderType.WEBCAM
    is_real_sensor: bool = True

    def __init__(
        self,
        camera_index: Optional[int] = None,
        capture_device: Any = None,
        min_absence_consecutive: int = 3,
        min_brightness: float = 15.0,
        max_brightness: float = 245.0,
        presence_area_threshold: float = 0.05,
        uncertainty_margin: float = 0.02,
    ) -> None:
        if camera_index is not None:
            self.camera_index = camera_index
        else:
            try:
                self.camera_index = int(os.getenv("SMARTLAB_WEBCAM_INDEX", "0"))
            except ValueError:
                self.camera_index = 0

        self._custom_capture = capture_device
        self._cap: Any = None
        self._min_absence_consecutive = max(1, min_absence_consecutive)
        self._min_brightness = min_brightness
        self._max_brightness = max_brightness
        self._presence_area_threshold = presence_area_threshold
        self._uncertainty_margin = uncertainty_margin

        self._state: PresenceState = PresenceState.UNKNOWN
        self._health_status: SensorHealthStatus = SensorHealthStatus.UNKNOWN
        self._confidence: Optional[float] = None
        self._timestamp: datetime = now_utc()
        self._is_running: bool = False
        self._consecutive_absence: int = 0
        self._bg_subtractor: Any = None
        self._frames_evaluated: int = 0
        self._lock = threading.RLock()
        self._permission_denied: bool = False

    def set_permission_denied(self, denied: bool = True) -> None:
        """Explicitly set camera permission denial (e.g. from OS privacy settings)."""
        with self._lock:
            self._permission_denied = denied
            if denied:
                self._health_status = SensorHealthStatus.PERMISSION_DENIED
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0

    def is_camera_available(self) -> bool:
        """Checks if the camera device is currently accessible and open."""
        with self._lock:
            if self._permission_denied:
                return False
            if self._cap is not None:
                try:
                    return bool(self._cap.isOpened())
                except Exception:
                    return False
            return False

    def is_healthy(self) -> bool:
        """Returns True if the camera provider is healthy and operational."""
        return self.get_health_status() == SensorHealthStatus.HEALTHY

    def get_health_status(self) -> SensorHealthStatus:
        with self._lock:
            return self._health_status

    def get_state(self) -> PresenceState:
        with self._lock:
            return self._state

    def get_confidence(self) -> Optional[float]:
        with self._lock:
            return self._confidence

    def get_timestamp(self) -> datetime:
        with self._lock:
            return self._timestamp

    @property
    def consecutive_absence(self) -> int:
        """Returns the current number of consecutive absence frames."""
        with self._lock:
            return self._consecutive_absence

    def start(self) -> None:
        """Initializes and opens the camera device and background subtractor."""
        with self._lock:
            if self._is_running and self._cap is not None:
                return

            if self._permission_denied:
                self._health_status = SensorHealthStatus.PERMISSION_DENIED
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                return

            try:
                if self._custom_capture is not None:
                    self._cap = self._custom_capture
                else:
                    self._cap = self._open_camera_with_fallback(self.camera_index)

                if self._cap is None or not self._cap.isOpened():
                    logger.warning("Webcam presence provider could not open camera device")
                    self._health_status = SensorHealthStatus.UNAVAILABLE
                    self._state = PresenceState.UNKNOWN
                    self._consecutive_absence = 0
                    self._is_running = False
                    return

                # Initialize background subtractor for motion/silhouette segmentation
                self._bg_subtractor = cv2.createBackgroundSubtractorMOG2(
                    history=300,
                    varThreshold=25,
                    detectShadows=False,
                )
                self._is_running = True
                self._health_status = SensorHealthStatus.HEALTHY
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                logger.info("Laptop webcam presence provider started successfully")
            except Exception as e:
                logger.error(f"Failed to start laptop webcam presence provider: {e}")
                self._health_status = SensorHealthStatus.UNAVAILABLE
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                self._is_running = False
                if self._cap is not None:
                    try:
                        self._cap.release()
                    except Exception:
                        pass
                    self._cap = None

    def _open_camera_with_fallback(self, preferred_index: int) -> Optional[Any]:
        """Attempts to open the preferred camera index, with fallback to 0 or 1 if failed."""
        candidate_indices = [preferred_index]
        for fallback in (0, 1):
            if fallback not in candidate_indices:
                candidate_indices.append(fallback)

        for idx in candidate_indices:
            try:
                # On Windows, DirectShow often avoids device contention
                cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW) if hasattr(cv2, "CAP_DSHOW") else cv2.VideoCapture(idx)
                if cap and cap.isOpened():
                    logger.info(f"Opened camera device at index {idx}")
                    return cap
                if cap:
                    cap.release()
            except Exception as err:
                logger.debug(f"Failed opening camera index {idx}: {err}")

        return None

    def stop(self) -> None:
        """Releases all camera resources and cleans up memory."""
        with self._lock:
            self._is_running = False
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception as e:
                    logger.debug(f"Exception during camera release: {e}")
                finally:
                    self._cap = None
            self._bg_subtractor = None
            self._health_status = SensorHealthStatus.UNAVAILABLE
            self._state = PresenceState.UNKNOWN
            self._consecutive_absence = 0
            logger.info("Laptop webcam presence provider stopped and camera released")

    def __del__(self) -> None:
        try:
            self.stop()
        except Exception:
            pass

    def _process_frame(self, frame: np.ndarray) -> tuple[PresenceState, float, SensorHealthStatus]:
        """Analyzes a single frame locally without storing or retaining image data.
        
        Evaluates lighting quality, covered lens, central foreground silhouette,
        and optical activity.

        NOTE ON CONFIDENCE:
        The returned confidence is an uncalibrated heuristic score on [0.0, 1.0],
        NOT a calibrated statistical probability.
        - For PRESENT: confidence is proportional to foreground occupancy and edge density (detection_score / 0.15).
        - For ABSENT: confidence represents heuristic certainty of scene emptiness, computed as
          max(0.85, 1.0 - confidence).
        """
        if frame is None or frame.size == 0:
            return PresenceState.UNKNOWN, 0.0, SensorHealthStatus.FAILED_FRAME_CAPTURE

        h, w = frame.shape[:2]
        if h < 10 or w < 10:
            return PresenceState.UNKNOWN, 0.0, SensorHealthStatus.LOW_QUALITY

        # 1. Grayscale conversion for luminance and texture
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # 2. Check for dark frame / covered lens / washed out frame
        mean_brightness = float(np.mean(gray))
        if mean_brightness < self._min_brightness or mean_brightness > self._max_brightness:
            # Cannot assess presence if lens is covered or pitch black
            return PresenceState.UNKNOWN, 0.0, SensorHealthStatus.LOW_QUALITY

        # 3. Focus on central Region of Interest (ROI) where a laptop user sits
        roi_y1 = int(h * 0.1)
        roi_y2 = int(h * 0.9)
        roi_x1 = int(w * 0.15)
        roi_x2 = int(w * 0.85)
        roi = gray[roi_y1:roi_y2, roi_x1:roi_x2]
        roi_area = float((roi_y2 - roi_y1) * (roi_x2 - roi_x1))

        # 4. Foreground motion / silhouette segmentation
        if self._bg_subtractor is None:
            self._bg_subtractor = cv2.createBackgroundSubtractorMOG2(history=300, varThreshold=25, detectShadows=False)

        fg_mask = self._bg_subtractor.apply(roi)
        self._frames_evaluated += 1
        if self._frames_evaluated <= 1:
            # First frame initializes the background subtractor model
            return PresenceState.UNKNOWN, 0.0, SensorHealthStatus.HEALTHY

        # Morphological opening to filter sensor noise
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        fg_cleaned = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
        fg_pixels = float(cv2.countNonZero(fg_cleaned))
        fg_ratio = fg_pixels / max(roi_area, 1.0)

        # 5. Central texture / edge density
        edges = cv2.Canny(roi, 50, 150)
        edge_ratio = float(cv2.countNonZero(edges)) / max(roi_area, 1.0)

        # 6. Combined score: foreground occupancy + edge texture
        detection_score = fg_ratio + (edge_ratio * 0.4)
        confidence = float(np.clip(detection_score / 0.15, 0.0, 1.0))

        # Check for uncertainty around threshold boundary
        diff = abs(detection_score - self._presence_area_threshold)
        if diff < self._uncertainty_margin:
            # Score is too close to detection boundary -> UNCERTAIN
            return PresenceState.UNKNOWN, confidence, SensorHealthStatus.UNCERTAIN_DETECTION

        if detection_score >= self._presence_area_threshold:
            return PresenceState.PRESENT, confidence, SensorHealthStatus.HEALTHY
        else:
            return PresenceState.ABSENT, max(0.85, 1.0 - confidence), SensorHealthStatus.HEALTHY

    def read_presence(self) -> PresenceReading:
        """Captures a frame, evaluates presence locally, and returns a verified PresenceReading.
        
        Applies temporal absence smoothing: single-frame absence detections do NOT immediately
        assert ABSENT. Instead, the provider reports UNKNOWN with the absence heuristic confidence
        while incrementing the absence streak. Only after min_absence_consecutive consecutive
        healthy absence frames is PresenceState.ABSENT asserted.
        """
        with self._lock:
            # Handle permission denial fail-closed
            if self._permission_denied:
                self._health_status = SensorHealthStatus.PERMISSION_DENIED
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                return PresenceReading(
                    state=PresenceState.UNKNOWN,
                    timestamp=now_utc(),
                    confidence=0.0,
                    provider_name=self.provider_name,
                    provider_type=self.provider_type,
                    health_status=SensorHealthStatus.PERMISSION_DENIED,
                    is_real_sensor=self.is_real_sensor,
                )

            # Auto-start if stopped
            if not self._is_running or self._cap is None:
                self.start()

            if not self._is_running or self._cap is None or not self._cap.isOpened():
                self._health_status = SensorHealthStatus.UNAVAILABLE
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                return PresenceReading(
                    state=PresenceState.UNKNOWN,
                    timestamp=now_utc(),
                    confidence=0.0,
                    provider_name=self.provider_name,
                    provider_type=self.provider_type,
                    health_status=SensorHealthStatus.UNAVAILABLE,
                    is_real_sensor=self.is_real_sensor,
                )

            # Frame capture
            try:
                ret, frame = self._cap.read()
            except Exception as e:
                logger.error(f"Camera frame capture exception: {e}")
                self._health_status = SensorHealthStatus.FAILED_FRAME_CAPTURE
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                return PresenceReading(
                    state=PresenceState.UNKNOWN,
                    timestamp=now_utc(),
                    confidence=0.0,
                    provider_name=self.provider_name,
                    provider_type=self.provider_type,
                    health_status=SensorHealthStatus.FAILED_FRAME_CAPTURE,
                    is_real_sensor=self.is_real_sensor,
                )

            if not ret or frame is None:
                self._health_status = SensorHealthStatus.FAILED_FRAME_CAPTURE
                self._state = PresenceState.UNKNOWN
                self._consecutive_absence = 0
                return PresenceReading(
                    state=PresenceState.UNKNOWN,
                    timestamp=now_utc(),
                    confidence=0.0,
                    provider_name=self.provider_name,
                    provider_type=self.provider_type,
                    health_status=SensorHealthStatus.FAILED_FRAME_CAPTURE,
                    is_real_sensor=self.is_real_sensor,
                )

            # Local processing - frame is NEVER stored or written to disk
            try:
                detected_state, confidence, health = self._process_frame(frame)
            except Exception as e:
                logger.error(f"Frame processing exception: {e}")
                detected_state = PresenceState.UNKNOWN
                confidence = 0.0
                health = SensorHealthStatus.DEGRADED
            finally:
                # Immediate memory release of raw frame
                del frame

            # Apply temporal smoothing for absence assertions
            if health == SensorHealthStatus.HEALTHY:
                if detected_state == PresenceState.ABSENT:
                    self._consecutive_absence += 1
                    if self._consecutive_absence >= self._min_absence_consecutive:
                        self._state = PresenceState.ABSENT
                    else:
                        # Smoothing in progress: do not assert ABSENT prematurely
                        self._state = PresenceState.UNKNOWN
                elif detected_state == PresenceState.PRESENT:
                    self._consecutive_absence = 0
                    self._state = PresenceState.PRESENT
                else:
                    self._consecutive_absence = 0
                    self._state = PresenceState.UNKNOWN
            else:
                # Degraded, dark, or uncertain: fail closed to UNKNOWN and reset absence counter
                self._consecutive_absence = 0
                self._state = PresenceState.UNKNOWN

            self._health_status = health
            self._confidence = confidence
            self._timestamp = now_utc()

            return PresenceReading(
                state=self._state,
                timestamp=self._timestamp,
                confidence=self._confidence,
                provider_name=self.provider_name,
                provider_type=self.provider_type,
                health_status=self._health_status,
                is_real_sensor=self.is_real_sensor,
            )


# Explicitly register LaptopWebcamPresenceProvider with PresenceValidator
PresenceValidator.register_approved_provider_class(
    LaptopWebcamPresenceProvider,
    PresenceProviderType.WEBCAM,
)
