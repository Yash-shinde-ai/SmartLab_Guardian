from __future__ import annotations

import numpy as np

from ml.features.feature_extractor import FeatureExtractor


class WorkstationStatePredictor:
    """Advisory workstation-state predictor with deterministic fallback.

    This class is intentionally decoupled from the safety engine and never performs
    shutdown or policy changes directly.
    """

    STATES = ("ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED")

    def __init__(self, model: object | None = None, model_version: str = "v1") -> None:
        self.model = model
        self.model_version = model_version
        self.feature_extractor = FeatureExtractor()

    def predict(self, payload: dict[str, object]) -> dict[str, object]:
        feature_vector = self.feature_extractor.extract(payload)
        return self.predict_from_features(feature_vector.to_dict())

    def predict_from_features(self, features: dict[str, object]) -> dict[str, object]:
        if self.model is None:
            state = self._safe_fallback(features)
            return {
                "state": state,
                "probabilities": {label: (0.25 if label == state else 0.25) for label in self.STATES},
                "model_version": self.model_version,
                "timestamp": None,
            }

        try:
            probabilities = self.model.predict_proba(np.asarray([[
                float(features["cpu_mean"]),
                float(features["cpu_max"]),
                float(features["cpu_std"]),
                float(features["memory_mean"]),
                float(features["memory_max"]),
                float(features["disk_activity"]),
                float(features["network_activity"]),
                float(features["idle_seconds"]),
                0.0,
                float(features["application_duration"]),
                0.0,
                0.0,
                0.0,
                float(features["time_of_day"]),
                float(features["day_of_week"]),
            ]], dtype=float))[0]
            labels = getattr(self.model, "classes_", self.STATES)
            state = labels[int(np.argmax(probabilities))]
            probs = {str(label): float(prob) for label, prob in zip(labels, probabilities)}
            return {
                "state": str(state),
                "probabilities": probs,
                "model_version": self.model_version,
                "timestamp": None,
            }
        except Exception:
            state = self._safe_fallback(features)
            return {
                "state": state,
                "probabilities": {label: (0.25 if label == state else 0.25) for label in self.STATES},
                "model_version": self.model_version,
                "timestamp": None,
            }

    def predict_vector(self, vector: np.ndarray) -> dict[str, object]:
        vector = np.asarray(vector, dtype=float).reshape(-1)
        if vector.shape[0] < 15:
            padded = np.zeros(15, dtype=float)
            padded[: vector.shape[0]] = vector
            vector = padded
        if self.model is None:
            return {
                "state": "IDLE",
                "probabilities": {label: 0.25 for label in self.STATES},
                "model_version": self.model_version,
                "timestamp": None,
            }
        try:
            labels = getattr(self.model, "classes_", self.STATES)
            probabilities = self.model.predict_proba(np.asarray([vector], dtype=float))[0]
            state = labels[int(np.argmax(probabilities))]
            return {
                "state": str(state),
                "probabilities": {str(label): float(prob) for label, prob in zip(labels, probabilities)},
                "model_version": self.model_version,
                "timestamp": None,
            }
        except Exception:
            return {
                "state": "IDLE",
                "probabilities": {label: 0.25 for label in self.STATES},
                "model_version": self.model_version,
                "timestamp": None,
            }

    @staticmethod
    def _safe_fallback(features: dict[str, object]) -> str:
        idle_seconds = float(features.get("idle_seconds", 0.0))
        cpu_mean = float(features.get("cpu_mean", 0.0))
        workload = str(features.get("workload_state", "NO_SIGNIFICANT_WORKLOAD")).upper()
        presence = str(features.get("presence_state", "UNKNOWN")).upper()
        if presence == "PRESENT":
            return "ACTIVE"
        if workload in {"ACTIVE_WORKLOAD", "BACKGROUND_WORK"}:
            return "BACKGROUND_WORK"
        if idle_seconds >= 1800 and cpu_mean < 20:
            return "LIKELY_UNUSED"
        return "IDLE"
