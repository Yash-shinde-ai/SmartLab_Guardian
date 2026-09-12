# Presence Provider

The agent consumes presence through `PresenceProvider`, which returns a `PresenceReading` containing `PRESENT`, `ABSENT`, or `UNKNOWN`, a timestamp, an optional confidence, and a provider name.

The current provider is `SimulatedPresenceProvider`. It is development-only, is labeled `SIMULATED`, and can be changed with `set_state` in tests or development code. When disabled, it returns `UNKNOWN` and rejects state changes. Production configuration must not expose simulator controls to remote clients.

A future `LD2410CPresenceProvider` may implement the same contract. It will be able to read an ESP32 DevKit V1 and LD2410C, but serial communication is intentionally not implemented in this phase. `UNKNOWN` is never converted to `ABSENT`.
