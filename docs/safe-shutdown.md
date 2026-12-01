# Phase 6: Safe Automated Shutdown

## Architecture
The automated shutdown workflow is designed for maximum safety, prioritizing the prevention of false or destructive shutdowns.
It operates downstream from the Decision Engine, relying on multiple checks before actually initiating a shutdown command.

The pipeline is as follows:
`Decision Engine -> Shutdown Eligibility -> Warning Manager -> Interactive Countdown -> Final Safety Gate -> Shutdown Provider`

## State Machine
The workflow uses a clear state machine implemented in `agent/app/core/shutdown_controller.py`:
- `NOT_ELIGIBLE`: Base state. The workstation is active, in use, or policy forbids shutdown.
- `CANDIDATE`: The Decision Engine has flagged the workstation as `SHUTDOWN_CANDIDATE`.
- `WARNING`: Active warning to the user.
- `COUNTDOWN`: Counting down before execution.
- `CANCELLED`: Execution aborted due to changes in state, user interaction, or safety check failure.
- `EXECUTING`: The Final Safety Gate has passed and the OS shutdown is being requested.
- `COMPLETED`: OS Shutdown requested successfully.
- `FAILED`: OS Shutdown requested but failed.

## Why a Positive Windows Shutdown Timeout is Prohibited
Microsoft's official documentation for `shutdown.exe` specifies:
> *"The `/f` parameter is implied when a value greater than 0 is specified for the `/t` parameter."*

Because any positive timeout (e.g., `shutdown /s /t 60`) forces running applications to terminate without saving, positive timeouts directly violate institutional data safety policy. Therefore, SmartLab Guardian **strictly prohibits positive `/t` values** and **never includes `/f`**.

## Application-Managed Warning Countdown
To avoid the implied force-kill behavior while still giving users ample warning to keep their PC on, SmartLab Guardian manages the entire 60-second countdown in user-space:
1. **Interactive Topmost GUI Dialog**: A visible dialog (`ShutdownWarningDialog`) appears centered on screen with live second-by-second countdown.
2. **Audio / Speech Prompts**: Audible synthesiser countdown reminders at key milestones.
3. **Continuous Input Tracking**: Monitored globally via Win32 `GetLastInputInfo` and locally via dialog key/mouse bindings.
4. **Zero-Timeout OS Dispatch**: Only after the full 60-second application countdown completes—and only if the Final Safety Gate passes—is `shutdown /s /t 0` dispatched. Because `/t 0` is used, Windows does not imply `/f`, allowing standard OS `WM_QUERYENDSESSION` / `WM_ENDSESSION` handling without forced termination.

## Limitations of Immediate Graceful Shutdown (`shutdown /s /t 0`)
- **Unsaved Work Prompts**: If an application has unsaved files (e.g. Word, Notepad, IDE), Windows presents the standard session prompt asking the user to save changes. Windows will not forcefully terminate it unless a user confirms or Windows system timeouts expire.
- **Post-Dispatch Reversal**: Because `/t 0` begins OS shutdown immediately after the SmartLab Guardian countdown finishes, `shutdown /a` cannot abort after command dispatch. Interactive cancellation is therefore concentrated during the 60-second SmartLab Guardian countdown preceding execution.

## Presence Sensor Architecture & Validation

### Transition from LD2410C / ESP32 to Built-in Laptop Webcam
SmartLab Guardian does **NOT** use the LD2410C mmWave sensor or ESP32 microcontrollers. Instead, experimental presence detection is transitioning to use the laptop's built-in webcam.

### Whitelist-Based Provider Validation (Replacing String Blacklists)
Prior versions relied on string-based checks (e.g. checking if `presence_provider != "SIMULATED"`). The shutdown safety audit identified this as a vulnerability because an arbitrary string in telemetry could falsely claim real sensor presence.

The architecture now enforces strict, whitelist-based validation via `PresenceValidator` (`agent/app/monitoring/presence.py`):
1. **Explicit Approved Class Registration**: Real physical providers must be explicitly registered via `PresenceValidator.register_approved_provider_class(provider_cls, provider_type)`. Unregistered classes or classes claiming `is_real_sensor=True` without registry approval are rejected (`UNAPPROVED_PROVIDER_IMPLEMENTATION`).
2. **Provider Object Verification**: The `ShutdownController` requires an attached live instance of an approved `BasePresenceProvider`. Arbitrary provider-name strings in JSON payloads without an attached approved instance are immediately rejected (`NO_PRESENCE_PROVIDER_ATTACHED`).
3. **Simulated Providers Prohibited from Real Shutdown**: `SimulatedPresenceProvider` is permanently marked `is_real_sensor=False` and `provider_type=SIMULATED`. It is available for testing and local simulation, but `PresenceValidator` unconditionally rejects it (`SIMULATED_PROVIDER_CANNOT_AUTHORIZE_SHUTDOWN`) and prevents it from ever being registered as an approved real sensor.
4. **Health Status & Staleness Checks**: Even approved providers must report `is_healthy() == True` and a health status of `HEALTHY`. Presence readings must have a timestamp within 30 seconds (`STALE_PRESENCE_READING`).

### Webcam Presence Safeguards & Privacy Rules
For the upcoming laptop built-in webcam provider:
1. **Local Processing Only**: All frames are analyzed locally in memory. No images or video feeds are ever stored, written to disk, or transmitted over the network.
2. **No Facial Recognition / Identification**: The detector only assesses gross physical presence (e.g., motion or human body silhouette). It does NOT perform facial recognition, facial landmark detection, or student identification.
3. **Fail-Closed on Uncertainty / Degradation**:
   - Camera permission denial (`PERMISSION_DENIED`)
   - Camera device unavailable or disconnected (`UNAVAILABLE`)
   - Failed frame capture (`FAILED_FRAME_CAPTURE`)
   - Stale frames (`STALE_DATA`)
   - Low quality / low lighting (`LOW_QUALITY`)
   - Ambiguous or low-confidence detection (`UNCERTAIN_DETECTION`)
   In all these circumstances, `PresenceReading` automatically forces `state = PresenceState.UNKNOWN`. An `UNKNOWN` state immediately blocks shutdown and instructs the Decision Engine to `KEEP_ON`.
4. **Strict Decoupling from Shutdown Execution**: The webcam provider only outputs passive `PresenceReading` telemetry. It has no access to the shutdown controller or OS shutdown provider, and can never trigger a shutdown.

## Pre-Command Cancellation Triggers
SmartLab Guardian cancels the shutdown sequence **before** any command is issued under any of the following conditions:
1. **Keyboard Activity**: User presses any key (detected globally via Win32 `GetLastInputInfo` or focused on the dialog).
2. **Mouse Activity**: User moves the cursor or clicks (detected globally via Win32 `GetLastInputInfo` or across the dialog window).
3. **Cancel Button**: User clicks "CANCEL SHUTDOWN" on the interactive warning dialog.
4. **Dialog Window Closed**: User closes the dialog ('X' button or Alt+F4).
5. **Dialog Initialization Failure**: The warning dialog process fails to spawn or crashes.
6. **Telemetry Staleness**: Telemetry age exceeds maximum threshold during countdown.
7. **Condition Change / Workload Started**: Protected workload starts, active lab schedule begins, or user presence is detected.

In all cancellation cases, the state immediately resets to `NOT_ELIGIBLE`, the warning dialog process is terminated, a cancellation event is recorded, and the OS shutdown provider is never invoked.

## Final Safety Gate (Immediate Pre-Execution Check)
Immediately when the application countdown reaches 0—prior to calling `provider.request_shutdown()`—the controller runs the `_evaluate_final_safety_gate`:
- Re-evaluates decision (`SHUTDOWN_CANDIDATE` and `LIKELY_UNUSED`).
- Validates telemetry freshness (`recorded_at` within fresh threshold).
- Validates presence provider authorization via `PresenceValidator` with an approved hardware provider instance and fresh healthy reading reporting confirmed `ABSENT` (rejects `UNKNOWN`, `PRESENT`, stale, missing, simulated, or unapproved presence providers).
- Confirms no protected or unknown workloads are running.
- Confirms no active keep-on overrides exist.
- Confirms lab schedules permit shutdown (`POST_SCHEDULE` or `NO_SCHEDULE`).
- Confirms user idle time exceeds threshold (`>= 300s`).
- Checks dialog process status (must not have exited abnormally).
- **Fail-Safe Exception Handling**: If any check fails or raises an unexpected exception, the gate rejects, cancels shutdown, and keeps the workstation on.

## Providers & Default Configuration Safeguards
The execution is decoupled via a `ShutdownProvider` abstract class:
- `WindowsShutdownProvider`: Executes `["shutdown", "/s", "/t", "0"]` (no `/f`, zero timeout).
- `MockShutdownProvider`: Bypasses actual shutdown and logs `SHUTDOWN_SIMULATED`.

By default:
- `SMARTLAB_SHUTDOWN_ENABLED=false` (Automated shutdown evaluation disabled by default)
- `SMARTLAB_SHUTDOWN_EXECUTION_ENABLED=false` (Uses `MockShutdownProvider` by default; real Windows execution is blocked)

Real execution remains disabled until a separate, explicit approval and configuration update.

