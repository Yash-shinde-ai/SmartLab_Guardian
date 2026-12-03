# IoT Integration Risks and Future Hardware Testing

## Physical and electrical risks

| Risk | Impact | Mitigation |
|---|---|---|
| Sensor or ESP32 voltage mismatch | Board damage or unreliable UART | Verify both board revisions, module markings, TX voltage, RX threshold, and power current |
| 5-V UART TX into ESP32 GPIO | ESP32 damage | Use confirmed 3.3-V output or a level shifter/divider |
| Insufficient ESP32 regulator current | Brownout and false sensor loss | Supply sensor separately or from VIN/5-V rail with common ground |
| Wrong UART pin assignment | No sensor communication | Verify board silkscreen and configure GPIO16 RX2/GPIO17 TX2 explicitly |
| Metal enclosure or antenna occlusion | Weak or false detections | Hardware test outside and inside the final mounting location |

## Sensor risks

| Risk | Impact | Mitigation |
|---|---|---|
| mmWave reflection or multipath | False presence or false absence | Perform bench and installation tests under actual room geometry |
| Stationary person not detected | False absence | Preserve UNKNOWN during uncertain or degraded readings |
| Small motion or breathing | False stationary/motion categorization | Require stable repeated evidence; validate final thresholds |
| Sensor drift | Long-term classification change | Store firmware and calibration metadata; schedule periodic field testing |
| UART desynchronization | Invalid target data | Detect frame headers/lengths and fail to UNKNOWN |
| Sensor restart or firmware mode change | Unexpected diagnostics format | Parse version-specific frames and mark unknown modes unhealthy |
| Sensor absent while PC remains online | Misinterpreted absence | Require sensor heartbeat and sensor health, not PC heartbeat alone |

## Network risks

| Risk | Impact | Mitigation |
|---|---|---|
| Wi-Fi disconnection | Event loss or stale readings | Persist a bounded buffer and replay with original IDs |
| DHCP or DNS failure | Backend unavailable | Continue buffered state and bounded backoff |
| Clock loss or drift | Invalid freshness and ordering | Synchronize NTP and hold readings until clock is valid |
| Certificate or TLS failure | Delivery blocked | Production HTTPS and certificate strategy require separate review |
| Backend replay storms | Duplicate load | Idempotent event IDs and bounded buffer |
| Duplicate event delivery | Double storage or state updates | Unique event ID and conflict handling |
| Replay arriving after newer live event | Out-of-order state overwrite | Timestamp ordering and replay freshness prohibition |

## Protocol risks

| Risk | Impact | Mitigation |
|---|---|---|
| Boolean-like string or number accepted | Invalid sensor state | Strict Pydantic boolean/type validation |
| Missing timestamp | Silent server fallback | Reject missing `recorded_at` with 422 |
| Future or stale timestamp | Incorrect freshness | Reject beyond 300-second future; cap freshness at 120 seconds |
| NaN or infinity | Serialization crashes or silent acceptance | Reject at Pydantic and range validation layers |
| Engineering range mismatch | Invalid diagnostics | Firmware/model-specific validation; unknown values omitted |
| Duplicate event ID with changed payload | Overwrite or replay ambiguity | Return conflict or already accepted only for identical payload |
| Replay stored as live | Live status or shutdown impact | `replayed=true` forces non-fresh in backend |

## Security and privacy risks

- Wi-Fi credentials must remain outside source control.
- An ESP32 payload must not carry passwords, documents, keystrokes, images,
  student identities, or user content.
- Sensor IDs must be generated without exposing MAC address or personal data.
- Device registration must prevent an arbitrary sensor from claiming a
  workstation.
- IoT authentication is a future hardware-design concern and must not reuse
  Admin bearer tokens.
- Debug logs must not print secrets or raw packet content.
- OTA firmware and TLS trust stores require a separate security review.

## Safety risks

The ESP32 presence reading must remain non-authoritative for shutdown until:

1. an approved hardware provider implementation exists;
2. provider identity is whitelisted;
3. sensor registration is authenticated;
4. heartbeat and reading freshness are validated;
5. readings pass a hardware safety validation period;
6. the existing rule engine remains the final authority;
7. ML remains unable to trigger shutdown.

The existing ML and webcam safeguards must not be weakened.

## Data persistence risks

Before adding a sensor table:

- confirm the Stage 2B migration head;
- show and approve an Alembic migration;
- preserve existing database rows;
- add a unique event-ID constraint;
- use timezone-aware recorded timestamps;
- add indexes for `(device_id, recorded_at)` and `(sensor_id, recorded_at)`;
- test PostgreSQL and SQLite behavior separately;
- never target `smartlab_guardian_audit` for tests.

No migration is included in this Phase A work.

## Future hardware test plan

### Bench tests

1. Measure ESP32 3.3-V UART TX and LD2410C TX voltage.
2. Verify UART baud and packet parsing.
3. Confirm VCC current, brownout, and grounding behavior.
4. Test firmware reboot and configuration persistence.
5. Test Wi-Fi, NTP, HTTP timeout, and local buffer behavior.

### Presence tests

1. Empty room: valid `ABSENT`.
2. Stationary seated person: valid `PRESENT`.
3. Moving person: valid `PRESENT`.
4. Person outside detection range: unknown or absent per sensor behavior.
5. Partial body/edge-of-zone: unknown or no-classification rather than false
   presence.
6. Furniture or fans: repeated false-positive observation.
7. Day/night and room lighting: mmWave should not rely on visible light.
8. UART disconnect, sensor reset, Wi-Fi loss, and NTP loss.

### Replay tests

1. Send reading, disconnect network, reconnect, and replay.
2. Confirm original event IDs and timestamps remain unchanged.
3. Confirm replayed readings are never fresh.
4. Confirm a replay cannot overwrite a newer reading.
5. Confirm duplicate replay creates no second row.

### Live compatibility tests

1. PC device remains online while sensor is offline.
2. Sensor remains online while PC telemetry is stale.
3. Sensor heartbeat expires after 60 seconds.
4. Presence is `UNKNOWN` after sensor loss.
5. Existing workstation decisions remain non-destructive.
6. Existing shutdown flags remain false.
