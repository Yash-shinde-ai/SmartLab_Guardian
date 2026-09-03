from __future__ import annotations

import pandas as pd

from ml.training.prototype_train import LABELS, build_session_aware_split


def test_session_aware_split_uses_one_session_per_label_per_split():
    df = pd.DataFrame(
        [
            {"label": "ACTIVE", "session_id": "active-s1"},
            {"label": "ACTIVE", "session_id": "active-s1"},
            {"label": "ACTIVE", "session_id": "active-s2"},
            {"label": "ACTIVE", "session_id": "active-s2"},
            {"label": "ACTIVE", "session_id": "active-s3"},
            {"label": "ACTIVE", "session_id": "active-s3"},
            {"label": "IDLE", "session_id": "idle-s1"},
            {"label": "IDLE", "session_id": "idle-s1"},
            {"label": "IDLE", "session_id": "idle-s2"},
            {"label": "IDLE", "session_id": "idle-s2"},
            {"label": "IDLE", "session_id": "idle-s3"},
            {"label": "IDLE", "session_id": "idle-s3"},
            {"label": "BACKGROUND_WORK", "session_id": "bg-s1"},
            {"label": "BACKGROUND_WORK", "session_id": "bg-s1"},
            {"label": "BACKGROUND_WORK", "session_id": "bg-s2"},
            {"label": "BACKGROUND_WORK", "session_id": "bg-s2"},
            {"label": "BACKGROUND_WORK", "session_id": "bg-s3"},
            {"label": "BACKGROUND_WORK", "session_id": "bg-s3"},
            {"label": "LIKELY_UNUSED", "session_id": "unused-s1"},
            {"label": "LIKELY_UNUSED", "session_id": "unused-s1"},
            {"label": "LIKELY_UNUSED", "session_id": "unused-s2"},
            {"label": "LIKELY_UNUSED", "session_id": "unused-s2"},
            {"label": "LIKELY_UNUSED", "session_id": "unused-s3"},
            {"label": "LIKELY_UNUSED", "session_id": "unused-s3"},
        ]
    )
    split = build_session_aware_split(df)
    assert split.train_sessions == ["active-s1", "bg-s1", "idle-s1", "unused-s1"]
    assert split.validation_sessions == ["active-s2", "bg-s2", "idle-s2", "unused-s2"]
    assert split.test_sessions == ["active-s3", "bg-s3", "idle-s3", "unused-s3"]
    assert split.train_samples == 8
    assert split.validation_samples == 8
    assert split.test_samples == 8
    for label in LABELS:
        assert len({*split.train_sessions, *split.validation_sessions, *split.test_sessions}) == 12
