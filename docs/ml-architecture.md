# ML Architecture

This phase adds a light-weight advisory ML layer for workstation-state classification only. It is intentionally separated from the deterministic safety engine and is never allowed to execute shutdown, reboot, policy changes, or administrative actions by itself.

## Safety boundary

The architecture is:

Telemetry + Activity + Presence + Workload + Schedule + Historical Features
-> Feature engineering
-> ML classifier
-> Predicted workstation state
-> Existing Safety/Decision Engine
-> Final decision

The existing safety engine remains the final authority. Any ML failure or unknown prediction falls back to the deterministic KEEP_ON rules.

## ML target states

The ML classifier predicts only:

- ACTIVE
- IDLE
- BACKGROUND_WORK
- LIKELY_UNUSED

It does not predict control states such as WARNING, SHUTDOWN_PENDING, SHUTDOWN, or OFFLINE.

## Privacy-safe feature set

The model uses only metadata-safe workstation features such as CPU, memory, disk, network, presence, workload, schedule, idle duration, application category, and time-based features. It does not collect typed content, browser credentials, screenshots, clipboard, microphone, webcam, file content, or raw personal data.

## Model usage

The production agent should consume an inference contract rather than training code. The selected model is treated as advisory and the final decision remains rule-based.
