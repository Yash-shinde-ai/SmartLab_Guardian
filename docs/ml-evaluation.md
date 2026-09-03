# ML Evaluation

The evaluation layer records accuracy, precision, recall, F1-score, confusion matrix, and classification report for each candidate model.

## Important metric

False LIKELY_UNUSED rate is prioritized because this is the dominant safety risk: a false unused prediction can incorrectly drive a future shutdown opportunity if it bypasses the rule engine.

## Models evaluated

- Decision Tree
- Random Forest
- Gradient Boosting

The selected model is not automatically the one with the highest accuracy; the project favors the safest and most interpretable model.
