# Phase 6: Safe Automated Shutdown

## Architecture
The automated shutdown workflow is designed for maximum safety, prioritizing the prevention of false shutdowns.
It operates downstream from the Decision Engine, relying on multiple checks before actually initiating a shutdown command.

The pipeline is as follows:
`Decision Engine -> Shutdown Eligibility -> Warning Manager -> Countdown Manager -> Final Safety Recheck -> Shutdown Controller`

## State Machine
The workflow uses a clear state machine implemented in `agent/app/core/shutdown_controller.py`:
- `NOT_ELIGIBLE`: Base state. The workstation is active, in use, or policy forbids shutdown.
- `CANDIDATE`: The Decision Engine has flagged the workstation as `SHUTDOWN_CANDIDATE`.
- `WARNING`: Active warning to the user.
- `COUNTDOWN`: Counting down before execution.
- `CANCELLED`: Execution aborted due to changes in state or user interaction.
- `EXECUTING`: A final safety recheck has passed and the OS shutdown is being requested.
- `COMPLETED`: OS Shutdown requested successfully.
- `FAILED`: OS Shutdown requested but failed.

## Eligibility & Final Recheck
Shutdown is ONLY eligible if the Decision Engine produces `SHUTDOWN_CANDIDATE`.
A fresh evaluation (Final Safety Recheck) is performed instantly before `EXECUTING` to ensure no changes (like user presence or active workload) have occurred during the countdown.

## OS Execution & Providers
The execution is decoupled via a `ShutdownProvider` abstract class.
- `WindowsShutdownProvider`: Executes `shutdown /s /t 0` for graceful Windows OS shutdown.
- `MockShutdownProvider`: Bypasses actual shutdown and logs `SHUTDOWN_SIMULATED`.

By default, the system requires `SMARTLAB_SHUTDOWN_EXECUTION_ENABLED=true` to use the real Windows provider, protecting developers and users from unexpected shutdowns during testing.
