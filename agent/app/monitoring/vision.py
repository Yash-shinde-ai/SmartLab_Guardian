"""Webcam vision: turns camera frames into seat signals, never images.

Privacy rules, enforced here:
* the camera opens only when the PC's config (SMARTLAB_VISION_ENABLED) AND the lab (dashboard switch) allow it,
  and it is released as soon as either says no, so the camera light goes off;
* frames are analysed in memory and dropped; nothing is written to disk or sent anywhere;
* only an Observation (camera status, person present, people count, confidence, model name) leaves this module.

Plugging in a deep-learning model
---------------------------------
Set SMARTLAB_VISION_DETECTOR to "package.module:ClassName". The class is created with no arguments and must have a
``name`` attribute and ``analyze(frame) -> Detection``, where ``frame`` is a BGR numpy array (OpenCV layout).
Without it, the built-in OpenCV face detector is used as a baseline. See docs/VISION.md.
"""

from __future__ import annotations

import importlib
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from .presence import PresenceProviderType, PresenceReading, PresenceState, SensorHealthStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Detection:
    person_present: bool
    people_count: int
    confidence: float | None = None


@dataclass(frozen=True)
class Observation:
    observed_at: datetime
    camera_status: str  # ACTIVE, BLOCKED or UNAVAILABLE
    person_present: bool | None = None
    people_count: int | None = None
    confidence: float | None = None
    model: str | None = None

    def as_payload(self) -> dict[str, Any]:
        return {
            "observed_at": self.observed_at.isoformat(), "camera_status": self.camera_status,
            "person_present": self.person_present, "people_count": self.people_count,
            "confidence": None if self.confidence is None else round(float(self.confidence), 3), "model": self.model,
        }


class Detector(Protocol):
    name: str

    def analyze(self, frame: Any) -> Detection: ...


class Camera(Protocol):
    def read(self) -> Any | None: ...
    def release(self) -> None: ...


class OpenCVCamera:
    """Grabs single frames from a local webcam with OpenCV (``pip install opencv-python``)."""

    def __init__(self, index: int = 0) -> None:
        import cv2  # noqa: PLC0415 - optional dependency, only loaded when vision is switched on

        self._cv2 = cv2
        backend = getattr(cv2, "CAP_DSHOW", 0)
        self._capture = cv2.VideoCapture(index, backend)
        if not self._capture.isOpened():
            raise OSError("Camera could not be opened")

    def read(self) -> Any | None:
        ok, frame = self._capture.read()
        return frame if ok else None

    def release(self) -> None:
        self._capture.release()


class HaarFaceDetector:
    """Baseline detector: OpenCV's bundled frontal-face cascade. Replace with a DL model for accuracy."""

    name = "opencv-haar-face"

    def __init__(self) -> None:
        import cv2  # noqa: PLC0415

        self._cv2 = cv2
        self._cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def analyze(self, frame: Any) -> Detection:
        gray = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2GRAY)
        faces = self._cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(60, 60))
        count = len(faces)
        return Detection(count > 0, count, 0.6 if count else 0.5)


def load_detector(spec: str) -> Detector:
    if not spec:
        return HaarFaceDetector()
    module_name, _, class_name = spec.partition(":")
    if not module_name or not class_name:
        raise ValueError("SMARTLAB_VISION_DETECTOR must look like package.module:ClassName")
    detector = getattr(importlib.import_module(module_name), class_name)()
    if not callable(getattr(detector, "analyze", None)):
        raise TypeError("The vision detector needs an analyze(frame) method")
    return detector


def frame_blocked(frame: Any, previous: Any | None) -> bool:
    """A covered lens is almost uniformly dark; a frozen driver returns the identical frame again."""
    try:
        mean, spread = float(frame.mean()), float(frame.std())
        if mean < 18 and spread < 10:
            return True
        return previous is not None and previous.shape == frame.shape and bool((previous == frame).all())
    except (AttributeError, TypeError, ValueError):
        return False


class VisionMonitor:
    """Samples the camera on a background thread and keeps only the latest Observation.

    It is also a presence provider for the shutdown decision: a person in front of the screen means PRESENT,
    even with no keyboard or mouse input (reading, watching a lecture).
    """

    provider_name = "WEBCAM"
    provider_type = PresenceProviderType.WEBCAM
    is_real_sensor = True

    def __init__(
        self,
        locally_enabled: bool,
        *,
        interval: float = 5.0,
        camera_factory: Callable[[], Camera] | None = None,
        detector_factory: Callable[[], Detector] | None = None,
        detector_spec: str = "",
        camera_index: int = 0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.locally_enabled = locally_enabled
        self.interval = max(1.0, interval)
        self._camera_factory = camera_factory or (lambda: OpenCVCamera(camera_index))
        self._detector_factory = detector_factory or (lambda: load_detector(detector_spec))
        self._clock = clock
        self._lock = threading.Lock()
        self._wanted = False
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._latest: Observation | None = None
        self._latest_at = 0.0
        self._sent: Observation | None = None
        self._camera: Camera | None = None
        self._detector: Detector | None = None
        self._previous_frame: Any | None = None

    # -- control ---------------------------------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._wanted

    def apply(self, lab_enabled: bool) -> None:
        """Start or stop sampling to match the lab switch. Safe to call every loop."""
        wanted = bool(self.locally_enabled and lab_enabled)
        if wanted == self._wanted:
            return
        self._wanted = wanted
        if wanted:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="smartlab-vision", daemon=True)
            self._thread.start()
            logger.info("Webcam vision started")
        else:
            self.stop()

    def stop(self) -> None:
        self._wanted = False
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=self.interval + 2)
        self._thread = None
        self._release()
        with self._lock:
            self._latest = None

    def _release(self) -> None:
        if self._camera is not None:
            try:
                self._camera.release()
            except Exception:  # noqa: BLE001
                pass
        self._camera, self._previous_frame = None, None

    # -- sampling --------------------------------------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            self.sample()
            self._stop.wait(self.interval)
        self._release()

    def sample(self) -> Observation:
        now = datetime.now(timezone.utc)
        try:
            if self._detector is None:
                self._detector = self._detector_factory()
            if self._camera is None:
                self._camera = self._camera_factory()
            frame = self._camera.read()
            if frame is None:
                self._release()  # reopen next time, the camera may have been unplugged
                observation = Observation(now, "UNAVAILABLE", model=getattr(self._detector, "name", None))
            elif frame_blocked(frame, self._previous_frame):
                observation = Observation(now, "BLOCKED", model=self._detector.name)
            else:
                found = self._detector.analyze(frame)
                observation = Observation(
                    now, "ACTIVE", found.person_present, max(0, int(found.people_count)), found.confidence, self._detector.name,
                )
            self._previous_frame = frame
            del frame  # the frame never outlives this call
        except Exception as exc:  # noqa: BLE001 - missing OpenCV, no camera, model error
            logger.warning("Webcam vision unavailable: %s", exc)
            self._release()
            observation = Observation(now, "UNAVAILABLE")
        with self._lock:
            self._latest, self._latest_at = observation, self._clock()
        return observation

    # -- results ---------------------------------------------------------------------------------------------
    def latest(self, max_age: float | None = None) -> Observation | None:
        with self._lock:
            if self._latest is None:
                return None
            if max_age is not None and self._clock() - self._latest_at > max_age:
                return None
            return self._latest

    def take_unsent(self) -> Observation | None:
        """The newest observation, once; the backend gets each sample exactly one time."""
        with self._lock:
            if self._latest is None or self._latest is self._sent:
                return None
            self._sent = self._latest
            return self._latest

    def get_health_status(self) -> SensorHealthStatus:
        observation = self.latest(max_age=self.interval * 3)
        if observation is None:
            return SensorHealthStatus.UNAVAILABLE
        if observation.camera_status != "ACTIVE":
            return SensorHealthStatus.UNAVAILABLE
        return SensorHealthStatus.HEALTHY

    def is_healthy(self) -> bool:
        return self.get_health_status() == SensorHealthStatus.HEALTHY

    def read_presence(self) -> PresenceReading:
        observation = self.latest(max_age=self.interval * 3)
        if observation is None or observation.camera_status != "ACTIVE" or observation.person_present is None:
            health = SensorHealthStatus.HEALTHY if (observation and observation.camera_status == "ACTIVE") else SensorHealthStatus.UNAVAILABLE
            return PresenceReading(
                PresenceState.UNKNOWN,
                datetime.now(timezone.utc),
                None,
                self.provider_name,
                provider_type=self.provider_type,
                health_status=health,
                is_real_sensor=self.is_real_sensor,
            )
        state = PresenceState.PRESENT if observation.person_present else PresenceState.ABSENT
        return PresenceReading(
            state,
            observation.observed_at,
            observation.confidence,
            self.provider_name,
            provider_type=self.provider_type,
            health_status=SensorHealthStatus.HEALTHY,
            is_real_sensor=self.is_real_sensor,
        )


class ReportedVision(VisionMonitor):
    """Service-side stand-in when the camera is sampled by the signed-in user's UI process.

    A Windows service runs in session 0 and cannot open the user's webcam, so the UI samples it and reports each
    Observation over the local IPC pipe. Reports are accepted only while vision is switched on.
    """

    def __init__(self, locally_enabled: bool, *, interval: float = 5.0, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(locally_enabled, interval=interval, camera_factory=lambda: None, detector_factory=lambda: None, clock=clock)

    def apply(self, lab_enabled: bool) -> None:
        self._wanted = bool(self.locally_enabled and lab_enabled)
        if not self._wanted:
            with self._lock:
                self._latest = None

    def stop(self) -> None:
        self.apply(False)

    def record(self, report: dict[str, Any]) -> bool:
        if not self._wanted:
            return False
        status = report.get("camera_status")
        if status not in {"ACTIVE", "BLOCKED", "UNAVAILABLE"}:
            raise ValueError("camera_status")
        present = report.get("person_present")
        count = report.get("people_count")
        confidence = report.get("confidence")
        if present is not None and not isinstance(present, bool):
            raise ValueError("person_present")
        if count is not None and (not isinstance(count, int) or not 0 <= count <= 20):
            raise ValueError("people_count")
        if confidence is not None and (not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1):
            raise ValueError("confidence")
        model = str(report.get("model") or "")[:80] or None
        observation = Observation(
            datetime.now(timezone.utc), status, present if status == "ACTIVE" else None,
            count if status == "ACTIVE" else None, confidence, model,
        )
        with self._lock:
            self._latest, self._latest_at = observation, self._clock()
        return True
