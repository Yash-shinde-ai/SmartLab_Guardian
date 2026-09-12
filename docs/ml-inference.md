# ML Inference

The inference layer exposes a small interface that returns only the advisory predicted state and optional probabilities.

## Contract

The predictor returns:

- state
- probabilities (when available)
- model_version
- timestamp

If the selected model cannot provide calibrated probabilities, the implementation must not fabricate a confidence score.

## Safety fallback

If the model fails to load, is unavailable, or cannot produce a valid prediction, the system falls back to the deterministic decision rules and keeps the workstation on.

## Rule-engine integration

The ML prediction is added to the decision context only as an informational signal. The final system decision remains governed by the existing deterministic engine.
