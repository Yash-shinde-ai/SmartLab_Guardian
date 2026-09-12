from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from joblib import dump
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier


LABELS = ["ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED"]
FEATURE_COLUMNS = [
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
]
NUMERIC_COLUMNS = [
    "cpu_mean",
    "cpu_max",
    "cpu_std",
    "memory_mean",
    "memory_max",
    "disk_activity",
    "network_activity",
    "idle_seconds",
    "application_duration",
    "time_of_day",
    "day_of_week",
]
CATEGORICAL_COLUMNS = [
    "application_category",
    "presence_state",
    "workload_state",
    "schedule_state",
]
MODEL_VERSION = "prototype-v1"
DATASET_VERSION = "v1"
FEATURE_SCHEMA_VERSION = "v1"


@dataclass
class SplitSummary:
    train_sessions: list[str]
    validation_sessions: list[str]
    test_sessions: list[str]
    train_samples: int
    validation_samples: int
    test_samples: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_dataset(raw_dir: str | Path) -> pd.DataFrame:
    raw_path = Path(raw_dir)
    if not raw_path.exists():
        raise FileNotFoundError(f"Dataset directory not found: {raw_path}")
    frames = [pd.read_csv(path) for path in sorted(raw_path.glob("*.csv"))]
    if not frames:
        raise ValueError(f"No dataset CSV files found in {raw_path}")
    df = pd.concat(frames, ignore_index=True)
    required = set(FEATURE_COLUMNS) | {"label", "session_id"}
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"Dataset missing required columns: {missing}")
    return df


def build_session_aware_split(df: pd.DataFrame) -> SplitSummary:
    sessions_by_label: dict[str, list[str]] = defaultdict(list)
    for label in LABELS:
        sessions = sorted(df.loc[df["label"] == label, "session_id"].dropna().unique().tolist())
        sessions_by_label[label] = sessions

    train_sessions: list[str] = []
    validation_sessions: list[str] = []
    test_sessions: list[str] = []
    for label in LABELS:
        sessions = sessions_by_label[label]
        if len(sessions) < 3:
            raise ValueError(f"Label {label} has fewer than 3 independent sessions: {len(sessions)}")
        train_sessions.append(sessions[0])
        validation_sessions.append(sessions[1])
        test_sessions.append(sessions[2])

    train_mask = df["session_id"].isin(train_sessions)
    validation_mask = df["session_id"].isin(validation_sessions)
    test_mask = df["session_id"].isin(test_sessions)

    summary = SplitSummary(
        train_sessions=sorted(train_sessions),
        validation_sessions=sorted(validation_sessions),
        test_sessions=sorted(test_sessions),
        train_samples=int(train_mask.sum()),
        validation_samples=int(validation_mask.sum()),
        test_samples=int(test_mask.sum()),
    )
    return summary


def make_preprocessor() -> ColumnTransformer:
    numeric_pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
    ])
    categorical_pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("onehot", OneHotEncoder(handle_unknown="ignore")),
    ])
    return ColumnTransformer(
        transformers=[
            ("numeric", numeric_pipeline, NUMERIC_COLUMNS),
            ("categorical", categorical_pipeline, CATEGORICAL_COLUMNS),
        ]
    )


def make_estimator(name: str):
    if name == "Decision Tree":
        return DecisionTreeClassifier(random_state=42, max_depth=4)
    if name == "Random Forest":
        return RandomForestClassifier(n_estimators=200, random_state=42, n_jobs=-1, class_weight="balanced")
    if name == "Gradient Boosting":
        return GradientBoostingClassifier(random_state=42)
    raise ValueError(f"Unsupported model: {name}")


def false_likely_unused_rate(y_true: pd.Series, y_pred: pd.Series) -> float:
    actual_non_unused = y_true != "LIKELY_UNUSED"
    if actual_non_unused.sum() == 0:
        return 0.0
    false_likely_unused = ((y_true != "LIKELY_UNUSED") & (y_pred == "LIKELY_UNUSED")).sum()
    return float(false_likely_unused / actual_non_unused.sum())


def evaluate_model(model_pipeline: Pipeline, X_test: pd.DataFrame, y_test: pd.Series, labels: list[str]) -> dict[str, Any]:
    predictions = model_pipeline.predict(X_test)
    cm = confusion_matrix(y_test, predictions, labels=labels)
    report = {
        "accuracy": float(accuracy_score(y_test, predictions)),
        "precision": float(precision_score(y_test, predictions, labels=labels, average="macro", zero_division=0)),
        "recall": float(recall_score(y_test, predictions, labels=labels, average="macro", zero_division=0)),
        "macro_f1": float(f1_score(y_test, predictions, labels=labels, average="macro", zero_division=0)),
        "weighted_f1": float(f1_score(y_test, predictions, labels=labels, average="weighted", zero_division=0)),
        "confusion_matrix": cm.tolist(),
        "false_likely_unused_rate": float(false_likely_unused_rate(y_test, pd.Series(predictions, index=y_test.index))),
        "labels": labels,
    }
    return report


def save_pipeline(model_pipeline: Pipeline, artifact_path: Path, metadata_path: Path, metadata: dict[str, Any]) -> None:
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    dump(model_pipeline, artifact_path)
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def main() -> None:
    base_dir = Path(__file__).resolve().parents[1]
    raw_dir = base_dir / "data" / "raw"
    dataset = load_dataset(raw_dir)
    split = build_session_aware_split(dataset)

    train_df = dataset[dataset["session_id"].isin(split.train_sessions)].copy()
    validation_df = dataset[dataset["session_id"].isin(split.validation_sessions)].copy()
    test_df = dataset[dataset["session_id"].isin(split.test_sessions)].copy()

    X_train = train_df[FEATURE_COLUMNS]
    X_val = validation_df[FEATURE_COLUMNS]
    X_test = test_df[FEATURE_COLUMNS]
    y_train = train_df["label"]
    y_val = validation_df["label"]
    y_test = test_df["label"]

    results: list[dict[str, Any]] = []
    selected_result: dict[str, Any] | None = None
    selected_name: str | None = None

    for model_name in ["Decision Tree", "Random Forest", "Gradient Boosting"]:
        estimator = make_estimator(model_name)
        pipeline = Pipeline([
            ("preprocessor", make_preprocessor()),
            ("model", estimator),
        ])
        pipeline.fit(X_train, y_train)

        val_report = evaluate_model(pipeline, X_val, y_val, LABELS)
        test_report = evaluate_model(pipeline, X_test, y_test, LABELS)
        result = {
            "model_name": model_name,
            "validation": val_report,
            "test": test_report,
        }
        results.append(result)

        candidate = test_report
        if selected_result is None or candidate["macro_f1"] > selected_result["macro_f1"]:
            selected_result = candidate
            selected_name = model_name

    if selected_name is None or selected_result is None:
        raise RuntimeError("No model was selected")

    selected_estimator = make_estimator(selected_name)
    selected_pipeline = Pipeline([
        ("preprocessor", make_preprocessor()),
        ("model", selected_estimator),
    ])
    selected_pipeline.fit(X_train, y_train)

    artifact_path = base_dir / "models" / f"workstation_state_{MODEL_VERSION}.joblib"
    metadata = {
        "model_name": selected_name,
        "model_version": MODEL_VERSION,
        "dataset_version": DATASET_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "training_date": datetime.now(timezone.utc).isoformat(),
        "split": split.as_dict(),
        "selected_test_report": selected_result,
        "prototype_status": "preliminary_prototype",
        "deterministic_safety_final_authority": True,
    }
    save_pipeline(selected_pipeline, artifact_path, base_dir / "models" / "prototype_metadata.json", metadata)

    print(json.dumps({
        "dataset_samples": int(len(dataset)),
        "sessions": int(dataset["session_id"].nunique()),
        "split": split.as_dict(),
        "results": results,
        "selected_model": {"model_name": selected_name, "report": selected_result},
        "artifact": str(artifact_path),
    }, indent=2))


if __name__ == "__main__":
    main()
