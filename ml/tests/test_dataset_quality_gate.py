from ml.data.validator import dataset_quality_report


def test_dataset_quality_report_flags_insufficient_data():
    rows = [
        {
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
        }
    ]
    report = dataset_quality_report(rows, min_sessions_per_class=3)
    assert report["status"] == "INSUFFICIENT_DATA"
    assert report["sufficient"] is False
