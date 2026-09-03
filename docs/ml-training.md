# ML Training

The project starts with lightweight baseline models and a reproducible workflow.

## Baseline pipeline

1. Collect privacy-safe telemetry
2. Engineer features into the schema
3. Apply validation and cleaning
4. Create train/validation/test split by session when possible
5. Evaluate decision tree, random forest, and gradient boosting
6. Select the model based on safety and engineering tradeoffs
7. Persist the artifact with provenance metadata

## Reproducibility

Record:

- random seed
- dataset version
- feature schema version
- model hyperparameters
- evaluation metrics
- timestamp

This project keeps the ML stack lightweight; no GPU or large neural network is required for the first version.
