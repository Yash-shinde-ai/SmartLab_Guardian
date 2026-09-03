# Decision Engine

`DecisionEngine.evaluate(WorkstationContext)` returns a structured `DecisionResult` with state, decision, reasons, signals, policy identity/version, timestamp, and `decision_confidence=None`. The confidence field is not an ML score.

The safety hierarchy is administrator override, protected workload, active schedule, physical presence, interaction, resource utilization, and idle duration. The final decisions are `KEEP_ON`, `SHUTDOWN_CANDIDATE`, `NO_ACTION`, and `UNKNOWN`.

A shutdown candidate requires reliable absent presence, long idle time, low resource activity, no protected workload, and a schedule that is over or absent. No shutdown command exists in this phase.
