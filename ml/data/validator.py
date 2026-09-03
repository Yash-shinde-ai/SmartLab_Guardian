from __future__ import annotations

import csv
from pathlib import Path

VALID_LABELS = {"ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED"}
REQUIRED_COLUMNS = {
    "timestamp",
    "session_id",
    "device_id",
    "label",
    "label_source",
    "label_timestamp",
    "presence_source",
    "dataset_version",
    "feature_schema_version",
    "cpu_mean",
    "cpu_max",
    "cpu_std",
    "memory_mean",
    "memory_max",
    "disk_activity",
    "network_activity",
    "idle_seconds",
    "application_category",
    "application_duration",
    "presence_state",
    "workload_state",
    "schedule_state",
    "time_of_day",
    "day_of_week",
}


class DatasetValidationError(ValueError):
    pass


def dataset_quality_report(rows: list[dict[str, object]], *, min_sessions_per_class: int = 3) -> dict[str, object]:
    valid_rows = validate_rows(rows)
    class_distribution = {label: 0 for label in sorted(VALID_LABELS)}
    sessions_per_class: dict[str, set[str]] = {label: set() for label in sorted(VALID_LABELS)}
    for row in valid_rows:
        label = str(row.get("label", "")).upper()
        class_distribution[label] += 1
        sessions_per_class[label].add(str(row.get("session_id", "")))

    session_counts = {label: len(sessions_per_class[label]) for label in sorted(VALID_LABELS)}
    sufficient = all(count >= min_sessions_per_class for count in session_counts.values())
    return {
        "samples": len(valid_rows),
        "sessions": len({str(row.get("session_id", "")) for row in valid_rows}),
        "class_distribution": {label: class_distribution[label] for label in sorted(VALID_LABELS)},
        "sessions_per_class": session_counts,
        "min_sessions_per_class": min_sessions_per_class,
        "sufficient": sufficient,
        "status": "SUFFICIENT_DATA" if sufficient else "INSUFFICIENT_DATA",
    }


def validate_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    if not rows:
        raise DatasetValidationError("Dataset is empty")

    missing_columns = REQUIRED_COLUMNS - set(rows[0].keys())
    if missing_columns:
        raise DatasetValidationError(f"Missing required columns: {sorted(missing_columns)}")

    normalized: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows):
        if set(row.keys()) != REQUIRED_COLUMNS:
            missing = sorted(REQUIRED_COLUMNS - set(row.keys()))
            extra = sorted(set(row.keys()) - REQUIRED_COLUMNS)
            raise DatasetValidationError(f"Row {index} has invalid schema; missing={missing}, extra={extra}")

        label = str(row.get("label", "")).upper()
        if label not in VALID_LABELS:
            raise DatasetValidationError(f"Row {index} has invalid label: {label}")

        key = (str(row.get("session_id", "")), str(row.get("timestamp", "")))
        if key in seen:
            continue
        seen.add(key)

        for field in ("cpu_mean", "cpu_max", "cpu_std", "memory_mean", "memory_max", "disk_activity", "network_activity"):
            try:
                float(row.get(field, 0.0))
            except (TypeError, ValueError):
                raise DatasetValidationError(f"Row {index} has invalid numeric field {field}")

        try:
            int(row.get("idle_seconds", 0))
            int(row.get("application_duration", 0))
            int(row.get("time_of_day", 0))
            int(row.get("day_of_week", 0))
        except (TypeError, ValueError):
            raise DatasetValidationError(f"Row {index} contains non-integer fields")

        normalized.append(row)

    return normalized


def load_dataset_csv(path: str | Path) -> list[dict[str, object]]:
    dataset_path = Path(path)
    if not dataset_path.exists():
        raise DatasetValidationError(f"Dataset file not found: {dataset_path}")

    with dataset_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    return validate_rows(rows)


def write_dataset_csv(rows: list[dict[str, object]], path: str | Path, *, overwrite: bool = False) -> Path:
    dataset_path = Path(path)
    if dataset_path.exists() and not overwrite:
        raise FileExistsError(f"Dataset already exists at {dataset_path}")
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    normalized = validate_rows(rows)

    with dataset_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted(REQUIRED_COLUMNS))
        writer.writeheader()
        for row in normalized:
            writer.writerow({field: row.get(field, "") for field in sorted(REQUIRED_COLUMNS)})
    return dataset_path
