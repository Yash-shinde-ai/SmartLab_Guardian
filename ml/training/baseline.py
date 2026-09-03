from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class DatasetSummary:
    samples: int
    sessions: int
    class_distribution: dict[str, int]


class BaselineMLTrainer:
    """Baseline trainer for the workstation-state label space.

    This intentionally avoids large neural models, and keeps the training pipeline
    lightweight and reproducible. The project may later swap in a better model,
    but the safety/decision engine remains the final authority.
    """

    LABELS = ("ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED")

    def __init__(self, random_state: int = 42) -> None:
        self.random_state = random_state

    def summarize(self, rows: list[dict[str, Any]]) -> DatasetSummary:
        class_distribution: dict[str, int] = {label: 0 for label in self.LABELS}
        sessions = set()
        for row in rows:
            label = str(row.get("label", "ACTIVE")).upper()
            if label in class_distribution:
                class_distribution[label] += 1
            sessions.add(str(row.get("session_id", "unknown-session")))
        return DatasetSummary(samples=len(rows), sessions=len(sessions), class_distribution=class_distribution)

    def train_test_split(self, rows: list[dict[str, Any]], test_fraction: float = 0.2):
        if len(rows) < 2:
            raise ValueError("At least two labeled rows are required")
        rng = np.random.default_rng(self.random_state)
        order = np.arange(len(rows))
        rng.shuffle(order)
        split_index = max(1, int(len(rows) * (1.0 - test_fraction)))
        train_idx = order[:split_index]
        test_idx = order[split_index:]
        return [rows[i] for i in train_idx], [rows[j] for j in test_idx]
