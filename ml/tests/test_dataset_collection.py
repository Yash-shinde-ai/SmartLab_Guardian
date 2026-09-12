from __future__ import annotations

from pathlib import Path

from ml.data.collector import DatasetCollector
from ml.data.validator import DatasetValidationError, validate_rows, write_dataset_csv


def test_dataset_collector_builds_labeled_feature_record():
    collector = DatasetCollector(device_id="test-device")
    record = collector.collect_single("ACTIVE", session_id="session-1")
    assert record["label"] == "ACTIVE"
    assert record["label_source"] == "HUMAN_LABELED"
    assert record["presence_source"] == "SIMULATED"
    assert record["device_id"] == "test-device"
    assert record["cpu_mean"] >= 0
    assert record["presence_state"] in {"PRESENT", "ABSENT"}


def test_dataset_validator_rejects_invalid_labels():
    rows = [{
        "timestamp": "2026-08-29T00:00:00+00:00",
        "session_id": "s1",
        "device_id": "d1",
        "label": "FAKE_LABEL",
        "label_source": "HUMAN_LABELED",
        "label_timestamp": "2026-08-29T00:00:00+00:00",
        "presence_source": "SIMULATED",
        "dataset_version": "v1",
        "feature_schema_version": "v1",
        "cpu_mean": 10,
        "cpu_max": 20,
        "cpu_std": 2,
        "memory_mean": 25,
        "memory_max": 40,
        "disk_activity": 1,
        "network_activity": 2,
        "idle_seconds": 30,
        "application_category": "productive",
        "application_duration": 10,
        "presence_state": "PRESENT",
        "workload_state": "NO_SIGNIFICANT_WORKLOAD",
        "schedule_state": "ACTIVE_SCHEDULE",
        "time_of_day": 14,
        "day_of_week": 2,
    }]
    try:
        validate_rows(rows)
        raise AssertionError("Expected invalid label to be rejected")
    except DatasetValidationError:
        pass


def test_dataset_storage_accepts_valid_rows(tmp_path):
    rows = [{
        "timestamp": "2026-08-29T00:00:00+00:00",
        "session_id": "s1",
        "device_id": "d1",
        "label": "ACTIVE",
        "label_source": "HUMAN_LABELED",
        "label_timestamp": "2026-08-29T00:00:00+00:00",
        "presence_source": "SIMULATED",
        "dataset_version": "v1",
        "feature_schema_version": "v1",
        "cpu_mean": 10,
        "cpu_max": 20,
        "cpu_std": 2,
        "memory_mean": 25,
        "memory_max": 40,
        "disk_activity": 1,
        "network_activity": 2,
        "idle_seconds": 30,
        "application_category": "productive",
        "application_duration": 10,
        "presence_state": "PRESENT",
        "workload_state": "NO_SIGNIFICANT_WORKLOAD",
        "schedule_state": "ACTIVE_SCHEDULE",
        "time_of_day": 14,
        "day_of_week": 2,
    }]
    target = tmp_path / "dataset.csv"
    written = write_dataset_csv(rows, target, overwrite=True)
    assert written.exists()
    assert target.stat().st_size > 0
