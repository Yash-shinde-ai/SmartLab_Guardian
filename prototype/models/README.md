# Prototype Model: MediaPipe Person Detection (OpenCV Zoo)

This directory contains experimental weights for testing offline person presence detection in an isolated developer prototype. **This is NOT a production dependency and is NOT used by the production agent.**

## Model Provenance & Metadata

- **Model Name**: `person_detection_mediapipe_2023mar.onnx`
- **Architecture**: MediaPipe BlazePose Person Detector (adapted for OpenCV DNN)
- **Authoritative Source**: [OpenCV Zoo: person_detection_mediapipe](https://github.com/opencv/opencv_zoo/tree/main/models/person_detection_mediapipe)
- **Download Source**: [Hugging Face: opencv/opencv_zoo](https://huggingface.co/opencv/opencv_zoo/resolve/main/models/person_detection_mediapipe/person_detection_mediapipe_2023mar.onnx)
- **File Size**: `11,990,159 bytes` (11.43 MiB)
- **Verified SHA-256 Checksum**: `47fd5599d6fa17608f03e0eb0ae230baa6e597d7e8a2c8199fe00abea55a701f`
- **License**: Apache License 2.0 (Google LLC / OpenCV)

## Privacy & Safety Invariants

1. **Class Scope**: Detects generic class `person` bounding boxes and coarse pose keypoint anchors.
2. **Zero Facial Recognition**: Does not compute face embeddings, facial identity, student recognition, or tracking.
3. **Local & Ephemeral**: Inference is executed strictly in-memory via CPU; frames are never written to disk or transmitted over the network.
4. **Shutdown Decoupling**: This prototype has zero connection to Windows shutdown, shutdown controller, or shutdown execution.
