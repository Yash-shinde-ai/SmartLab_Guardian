# ML Data Collection Guide

This guide describes the development-only workflow for collecting a real workstation-state dataset without violating the privacy or safety boundaries of the project.

## Supported classes

- ACTIVE
- IDLE
- BACKGROUND_WORK
- LIKELY_UNUSED

## Labeling policy

Each sample must include:

- label
- label_source
- session_id
- timestamp
- presence_source
- dataset_version
- feature_schema_version

For the initial dataset, use the existing simulator as the presence source and prefer `HUMAN_LABELED` for manually observed states.

## Collection procedure

### ACTIVE

- Start collection with `--label ACTIVE`
- Use the PC normally for the configured duration
- Keep presence present and avoid forcing an artificial idle state

### IDLE

- Stop interacting for the duration of the collection window
- Keep the workstation logged in
- Ensure the workload remains minimal

### BACKGROUND_WORK

- Start a controlled computational workload such as a Python benchmark
- Avoid interacting with the computer during sampling
- Keep presence present or simulated as present if matching the actual observation

### LIKELY_UNUSED

- Leave the workstation without interaction
- Set presence to ABSENT using the simulator
- Ensure there is no protected workload and the system is not in an active schedule

## Storage

The collector writes to the raw CSV dataset directory under `ml/data/raw/`.

## Privacy

Only aggregate metadata is collected:

- CPU
- memory
- disk
- network
- idle duration
- application category
- application duration
- presence state
- workload state
- schedule state
- time/day features

The collector does not collect typed content, passwords, screenshots, clipboard, audio, video, file contents, or browser credentials.

## Validation

Use the dataset validator before training or storing final datasets. It checks labels, required columns, numeric ranges, timestamp integrity, and duplication rules.

## Limitation

This is not a substitute for real hardware presence sensors. It is a safe and repeatable development dataset workflow for the current project state.
