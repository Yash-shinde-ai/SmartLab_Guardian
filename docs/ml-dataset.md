# ML Dataset

The dataset is intentionally minimal and privacy-safe. It consists of aggregated workstation telemetry and labeling metadata, not raw content streams.

## Required fields

- cpu_mean
- cpu_max
- cpu_std
- memory_mean
- memory_max
- disk_activity
- network_activity
- idle_seconds
- application_category
- application_duration
- presence_state
- workload_state
- schedule_state
- time_of_day
- day_of_week
- label
- label_source
- label_timestamp
- session_id
- device_id
- presence_source
- dataset_version
- feature_schema_version

## Label sources

Labels are marked as one of:

- RULE_LABELED
- HUMAN_LABELED

These are not treated as guaranteed ground truth; they are controlled annotations used to bootstrap a lightweight model.

## Collection workflow

The dataset collector creates real workstation observations for four controlled scenarios:

- ACTIVE
- IDLE
- BACKGROUND_WORK
- LIKELY_UNUSED

Each scenario uses a development-time sampling loop and records timestamped feature vectors with the label that was assigned during collection. The presence source is recorded as `SIMULATED` until a real hardware presence sensor exists.

## Sampling

The default collection interval is five seconds and the collection duration is configurable. The dataset is intentionally aggregate-only and does not include typed content, clipboard contents, screenshots, URLs, keystrokes, audio, video, or file contents.

## Validation rules

Before training, the pipeline validates:

- no missing values
- valid labels
- numeric ranges
- valid timestamps
- session IDs
- duplicate samples
- class distribution
- no leakage from future windows

The dataset should be split by session whenever practical to avoid leakage between correlated windows.

## Storage

The raw dataset is stored under `ml/data/raw/` and the processed dataset can be written under `ml/data/processed/`. The output format is CSV by default, which keeps the collection pipeline simple and inspectable.

## Current limitations

At present this is a real metadata-only dataset collection workflow, not a trained model. It intentionally avoids artificial data generation and only records what is already available in the environment without violating privacy boundaries.
