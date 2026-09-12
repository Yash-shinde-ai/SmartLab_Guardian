# Workstation States

The deterministic state engine can produce `ACTIVE`, `IDLE`, `BACKGROUND_WORK`, `LIKELY_UNUSED`, `UNKNOWN`, `WARNING`, `SHUTDOWN_PENDING`, and `OFFLINE`. This phase only evaluates state and produces an advisory decision; it does not warn or shut down a workstation.

Protected workloads are configured by policy and are classified using process identity plus resource activity. A process name alone is not sufficient evidence. Presence, interaction, workload, schedule, and policy uncertainty are represented explicitly.

Presence or workload `UNKNOWN`, invalid policy, unknown schedule, or missing idle evidence produces `KEEP_ON` or another non-destructive result.
