# Webcam vision

## What it is for

| Use | Signal | Effect |
| --- | --- | --- |
| Smarter shutdown | Person at the seat | Counts as presence even without keyboard or mouse input (reading, watching a lecture), so the PC is not treated as idle |
| Exam integrity | Two or more people, or empty seat | `MULTIPLE_PEOPLE` / `SEAT_EMPTY` HIGH alerts during Exam Mode |
| Tamper | Lens covered or frozen picture | `CAMERA_BLOCKED` alert (HIGH during an exam) |
| After-hours | Person present outside class hours | `AFTER_HOURS_PRESENCE` (only with `SMARTLAB_AFTER_HOURS_ALERTS=1`) |

Face recognition (identifying *who* someone is) is deliberately not included. It processes biometric data, which
under India's DPDP Act 2023 needs explicit consent and a retention policy. Add it only after the institution
decides to, with consent forms in place.

## Privacy model

- **Off by default, two switches.** The lab switch on the Webcam Vision page (Lab Admin) and the PC's own
  `SMARTLAB_VISION_ENABLED` (installer flag `-EnableVision`). If either is off, the camera is released and its light
  goes out.
- **Frames never leave the PC.** Each frame is analysed in memory and dropped. Only these values are sent:
  camera status, person present, people count, confidence and model name.
- **Visible to students.** The SmartLab window shows "Camera active, seat presence only, no video is recorded".
- **Switching a lab off** deletes the stored signals for its PCs.

Where the camera is read: a Windows service cannot open the user's webcam, so in production the student UI process
samples the camera and passes the numbers to the service over the local IPC pipe. The service validates every
report before using it.

## Plugging in a deep-learning model

The built-in detector is OpenCV's face cascade, a baseline. To use your own model, install it into the agent's
environment and set:

    SMARTLAB_VISION_DETECTOR=my_models.seat:SeatDetector
    SMARTLAB_VISION_INTERVAL=5          # seconds between samples
    SMARTLAB_VISION_CAMERA_INDEX=0

The class is created with no arguments and needs a `name` and an `analyze(frame)` method:

```python
from agent.app.monitoring.vision import Detection

class SeatDetector:
    name = "yolov8n-person-v1"

    def __init__(self):
        self.model = load_my_model()          # load once

    def analyze(self, frame):                 # frame: BGR numpy array (OpenCV layout)
        people = [box for box in self.model(frame) if box.label == "person" and box.score > 0.5]
        best = max((box.score for box in people), default=0.0)
        return Detection(person_present=bool(people), people_count=len(people), confidence=best)
```

Suggested models:
- Person detectors such as YOLOv8n / YOLO11n or MobileNet-SSD, run on CPU with ONNX Runtime or OpenVINO.
- A head-pose model if you later want "looking at the screen" signals.

Keep the interval at 3 seconds or more so lab PCs stay responsive. Train and benchmark on a proper machine; the
agent only runs inference.
