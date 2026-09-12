from __future__ import annotations

import numpy as np

from ml.features.feature_extractor import FeatureExtractor, WorkstationFeatures
from ml.inference.predictor import WorkstationStatePredictor


def test_feature_extractor_builds_expected_feature_set():
    features = FeatureExtractor().extract({
        "cpu_mean": 25.0,
        "cpu_max": 60.0,
        "cpu_std": 11.0,
        "memory_mean": 40.0,
        "memory_max": 80.0,
        "disk_activity": 5.0,
        "network_activity": 3.0,
        "idle_seconds": 120,
        "application_category": "productive",
        "application_duration": 900,
        "presence_state": "PRESENT",
        "workload_state": "BACKGROUND_WORK",
        "schedule_state": "POST_SCHEDULE",
        "time_of_day": 20,
        "day_of_week": 2,
    })

    assert isinstance(features, WorkstationFeatures)
    assert set(features.to_dict().keys()) >= {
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


def test_predictor_uses_safe_fallback_when_model_unavailable():
    predictor = WorkstationStatePredictor(model=None, model_version="unavailable")
    result = predictor.predict({
        "cpu_mean": 2.0,
        "cpu_max": 3.0,
        "cpu_std": 1.0,
        "memory_mean": 10.0,
        "memory_max": 15.0,
        "disk_activity": 1.0,
        "network_activity": 0.0,
        "idle_seconds": 2000,
        "application_category": "idle",
        "application_duration": 120,
        "presence_state": "ABSENT",
        "workload_state": "NO_SIGNIFICANT_WORKLOAD",
        "schedule_state": "POST_SCHEDULE",
        "time_of_day": 22,
        "day_of_week": 5,
    })

    assert result["state"] in {"IDLE", "LIKELY_UNUSED", "ACTIVE", "BACKGROUND_WORK"}
    assert result["model_version"] == "unavailable"
    assert "probabilities" in result


def test_predictor_accepts_numpy_feature_vectors():
    predictor = WorkstationStatePredictor(model=None, model_version="test")
    feature_vector = np.array([
        5.0, 10.0, 2.0,
        20.0, 25.0, 1.0,
        1.0, 10, 0,
        50, 0, 0,
        14, 2,
    ], dtype=float)
    result = predictor.predict_vector(feature_vector)
    assert result["state"] in {"ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED"}
