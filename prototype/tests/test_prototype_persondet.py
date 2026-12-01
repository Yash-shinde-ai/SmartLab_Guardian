"""Unit tests for isolated MediaPipe Person Detection Prototype.

Tests mock network outputs to verify:
1. No person detected (sub-threshold logits)
2. One person detected
3. Overlapping duplicate boxes suppressed by NMS
4. Multiple distinct people preserved
5. Malformed tensors rejected with clean exceptions
6. Invalid bounding boxes and NaN/Inf values handled gracefully
7. Layer order invariance (OpenCV 4.x vs OpenCV 5.0 layer ordering)
"""

import sys
from pathlib import Path
import numpy as np
import pytest

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from prototype.mp_persondet import MPPersonDet

MODEL_PATH = REPO_ROOT / "prototype/models/person_detection_mediapipe_2023mar.onnx"


@pytest.fixture(scope="module")
def detector():
    """Instantiates MPPersonDet with verified model weights."""
    assert MODEL_PATH.exists(), f"Model weights not found at {MODEL_PATH}"
    det = MPPersonDet(str(MODEL_PATH), scoreThreshold=0.5, nmsThreshold=0.3)
    return det


def create_blank_outputs(num_anchors=2254):
    """Creates default zero box deltas and low-confidence (-10.0 logit) score tensor."""
    box_landmark = np.zeros((1, num_anchors, 12), dtype=np.float32)
    scores = np.full((1, num_anchors, 1), -10.0, dtype=np.float32)
    return box_landmark, scores


class TestPrototypePersonDet:
    def test_no_person(self, detector):
        """When all logits are sub-threshold, output should be empty shape (0, 13)."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))
        # Pass OpenCV 5.0 order: [scores, box_landmark]
        results = detector._postprocess([scores, box_landmark], np.array([640, 480]), np.array([0, 80]))
        assert results.shape == (0, 13)

    def test_one_person(self, detector):
        """Single anchor with high score should produce exactly one person detection."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))
        anchor_idx = 100

        # Logit 2.5 -> Sigmoid(2.5) ≈ 0.924
        scores[0, anchor_idx, 0] = 2.5
        box_landmark[0, anchor_idx, 0:4] = [0.0, 0.0, 50.0, 80.0]

        results = detector._postprocess([scores, box_landmark], np.array([640, 480]), np.array([0, 80]))
        assert len(results) == 1
        det = results[0]
        assert det[0] < det[2]  # x1 < x2
        assert det[1] < det[3]  # y1 < y2
        assert det[-1] > 0.90  # score

    def test_overlapping_duplicate_boxes_suppressed_by_nms(self, detector):
        """Two overlapping anchors for the same person must be deduplicated by NMS."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))

        # Anchor 200: Primary detection, score logit 3.0 (sigmoid ≈ 0.95)
        # Anchor 201: Duplicate sub-anchor at identical anchor center, score logit 2.0 (sigmoid ≈ 0.88)
        # Both predict virtually identical box boundaries: [cxy=0, wh=80]
        scores[0, 200, 0] = 3.0
        box_landmark[0, 200, 0:4] = [0.0, 0.0, 80.0, 100.0]

        scores[0, 201, 0] = 2.0
        box_landmark[0, 201, 0:4] = [1.0, 1.0, 78.0, 98.0]

        # In OpenCV 5.0 order
        results = detector._postprocess([scores, box_landmark], np.array([640, 480]), np.array([0, 80]))

        # Must suppress anchor 201 and keep only the higher-confidence anchor 200
        assert len(results) == 1
        assert np.isclose(results[0, -1], 1.0 / (1.0 + np.exp(-3.0)), atol=1e-3)

    def test_multiple_distinct_people(self, detector):
        """Two distant anchors on opposite sides of the frame must both be preserved."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))

        # Person 1 on left side (Anchor 0: anchor x ≈ 0.018)
        scores[0, 0, 0] = 2.5
        box_landmark[0, 0, 0:4] = [0.0, 0.0, 30.0, 40.0]

        # Person 2 on right side (Anchor 48: anchor x ≈ 0.875)
        scores[0, 48, 0] = 2.5
        box_landmark[0, 48, 0:4] = [0.0, 0.0, 30.0, 40.0]

        results = detector._postprocess([scores, box_landmark], np.array([640, 480]), np.array([0, 80]))
        assert len(results) == 2
        # Boxes should be horizontally separated across the frame
        box1_center_x = (results[0, 0] + results[0, 2]) / 2.0
        box2_center_x = (results[1, 0] + results[1, 2]) / 2.0
        assert abs(box1_center_x - box2_center_x) > 300.0

    def test_layer_order_inversion(self, detector):
        """Detector must accept both [scores, boxes] and [boxes, scores] identically."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))
        scores[0, 300, 0] = 2.0
        box_landmark[0, 300, 0:4] = [0.0, 0.0, 40.0, 60.0]

        # OpenCV 5.0 order: [scores, box_landmark]
        res1 = detector._postprocess([scores, box_landmark], np.array([640, 480]), np.array([0, 80]))

        # OpenCV 4.x order: [box_landmark, scores]
        res2 = detector._postprocess([box_landmark, scores], np.array([640, 480]), np.array([0, 80]))

        assert len(res1) == 1
        assert len(res2) == 1
        np.testing.assert_allclose(res1, res2, rtol=1e-5)

    def test_malformed_tensors(self, detector):
        """Malformed or incomplete tensor outputs must raise clean ValueErrors."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))

        # 1. Fewer than 2 tensors
        with pytest.raises(ValueError, match="Expected at least 2 output tensors"):
            detector._postprocess([scores], np.array([640, 480]), np.array([0, 80]))

        # 2. None tensor list
        with pytest.raises(ValueError, match="Expected at least 2 output tensors"):
            detector._postprocess(None, np.array([640, 480]), np.array([0, 80]))

        # 3. Non-array items
        with pytest.raises(ValueError, match="must be numpy.ndarray instances"):
            detector._postprocess(["invalid", "tensors"], np.array([640, 480]), np.array([0, 80]))

        # 4. Wrong dimensions (not 3D)
        with pytest.raises(ValueError, match="must be 3-dimensional"):
            detector._postprocess([scores[0], box_landmark[0]], np.array([640, 480]), np.array([0, 80]))

        # 5. Incompatible channel sizes (neither is 12)
        with pytest.raises(ValueError, match="Unexpected tensor channel dimensions"):
            wrong_channels = np.zeros((1, len(detector.anchors), 5), dtype=np.float32)
            detector._postprocess([scores, wrong_channels], np.array([640, 480]), np.array([0, 80]))

        # 6. Anchor count mismatch
        with pytest.raises(ValueError, match="Tensor anchor count mismatch"):
            wrong_count_scores = np.zeros((1, 50, 1), dtype=np.float32)
            wrong_count_boxes = np.zeros((1, 50, 12), dtype=np.float32)
            detector._postprocess([wrong_count_scores, wrong_count_boxes], np.array([640, 480]), np.array([0, 80]))

    def test_invalid_bounding_boxes_handled_gracefully(self, detector):
        """Degenerate (zero/negative width) and NaN/Inf boxes must be handled safely."""
        box_landmark, scores = create_blank_outputs(len(detector.anchors))

        # Anchor with inverted box: wh_delta = [-50.0, -50.0]
        scores[0, 400, 0] = 5.0  # High score, but invalid geometry
        box_landmark[0, 400, 0:4] = [0.0, 0.0, -100.0, -100.0]

        # Anchor with NaN
        scores[0, 401, 0] = np.nan
        box_landmark[0, 401, 0:4] = [np.nan, np.nan, np.nan, np.nan]

        # Anchor with Inf
        scores[0, 402, 0] = np.inf
        box_landmark[0, 402, 0:4] = [np.inf, np.inf, 50.0, 50.0]

        # Valid anchor alongside invalid ones
        scores[0, 500, 0] = 2.5
        box_landmark[0, 500, 0:4] = [0.0, 0.0, 40.0, 60.0]

        # Should not crash; invalid boxes are suppressed/filtered out
        results = detector._postprocess([scores, box_landmark], np.array([640, 480]), np.array([0, 80]))
        assert len(results) == 1  # Only the valid anchor survives
        assert results[0, -1] > 0.90
