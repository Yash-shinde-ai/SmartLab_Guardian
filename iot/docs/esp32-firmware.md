# ESP32 Firmware Implementation Plan

## Target

- ESP32 DevKit V1
- HLK-LD2410C mmWave presence sensor
- Arduino framework or ESP-IDF
- Wi-Fi HTTP transport
- Local event buffering

No firmware is to be generated or flashed during documentation or simulator
work. This file defines implementation boundaries for a future approved phase.

## Firmware modules

### 1. Configuration

- Stable `sensor_id`
- `device_id`
- Wi-Fi SSID and credential storage
- Backend base URL
- Firmware version
- UART pin assignments
- Presence and heartbeat intervals

Secrets must not be compiled into source control. Production credentials should
use secure provisioning or NVS storage, with non-secret defaults in example
configuration.

### 2. Clock synchronization

- Connect to Wi-Fi.
- Synchronize UTC time with NTP.
- Mark sensor readings as unknown until the clock is valid.
- Send `recorded_at` only as epoch seconds.
- On clock rollback or leap conditions, reject timestamps that cannot be
  normalized safely.

### 3. HLK-LD2410C parser

- Open UART at the baud rate and protocol mode configured for the actual sensor
  firmware.
- Parse only validated engineering frames.
- Never infer absence from UART silence, timeout, or partial frame.
- Track sensor parser health separately from presence state.
- Reset stale target state after a bounded no-frame interval.
- Convert sensor output into `PRESENT`, `ABSENT`, or `UNKNOWN`.

Absence is only a valid sensor conclusion after the sensor reports a valid no-
target state. Degraded UART communication and parser uncertainty produce
`UNKNOWN`.

### 4. HTTP client

- Use HTTPS in production where certificate validation is available.
- Use registration, reading, and heartbeat endpoints defined by the protocol.
- Generate UUID event IDs without relying on backend-generated IDs.
- Apply request and DNS timeouts.
- Return permanent `422`, `404`, or duplicate responses to the buffer manager
  for distinct handling.

### 5. Local buffer

- Store original payload JSON and event IDs.
- Store bounded events in flash or NVS.
- Preserve event IDs and original timestamps.
- On resend, copy payload and set `replayed: true`.
- Remove an event only after confirmed backend acceptance.
- Drop permanent malformed events only after recording a local diagnostic counter.
- Never delete a buffered event merely because of Wi-Fi failure.

### 6. State machine

```text
BOOT
 -> LOAD_CONFIG
 -> CONNECT_WIFI
 -> SYNC_TIME
 -> REGISTER_SENSOR
 -> READ_SENSOR
 -> EVALUATE_HEALTH
 -> POST_READING/HEARTBEAT
 -> BUFFER_OR_DELIVER
 -> BACKOFF_OR_LOOP
```

No state in this machine invokes a workstation shutdown.

## Timing

Recommended values:

- NTP synchronization retry: 30 seconds
- Presence polling: 250–1000 milliseconds
- Reading publication: 5 seconds or on a confirmed state change
- Heartbeat: 10 seconds
- Heartbeat offline threshold: 60 seconds
- HTTP timeout: 3 seconds
- Maximum delivery attempts: 3 before normal backoff

State-change publishing should include an ordered event timestamp. Periodic
heartbeat traffic must not appear as presence activity.

## Sensor health

The firmware should distinguish:

- `HEALTHY`: valid data and successful parsing
- `DEGRADED`: partial or noisy valid data
- `UNAVAILABLE`: no UART frames or parser failure
- `UNKNOWN`: no defensible state

Sensor loss must force presence to `UNKNOWN`. Only `HEALTHY` data can produce
`PRESENT` or `ABSENT`.

## Networking recovery

On Wi-Fi loss:

- cancel outstanding HTTP requests;
- preserve the original buffered events;
- increment a local network-loss counter;
- continue reading and buffering sensor readings subject to bounded storage;
- reconnect and synchronize time;
- re-register only if required;
- replay events oldest first with `replayed: true`.

If NTP synchronization is lost, reading delivery should stop or the payload
should be held until timestamps can be safely established.

## Security boundaries

- No cross-origin browser behavior is involved.
- ESP32 payloads must not include credentials or tokens.
- Future backend authentication for IoT devices should use a dedicated
  capability or token, not reuse a human Admin login.
- Debug output must not log Wi-Fi credentials or user-identifying data.
- Firmware OTA and TLS key handling require separate security review.

## Shutdown boundary

The firmware must not expose an endpoint or command for shutdown. The ESP32
must not import PC decision results, execute Windows commands, or claim to
authorize absence. Backend and Agent shutdown authority remain unchanged.
