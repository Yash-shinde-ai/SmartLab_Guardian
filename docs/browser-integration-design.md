# Browser Integration Design

The current web monitor safely detects Chrome, Edge, and Firefox processes. Process APIs do not expose reliable real-time URLs, so the default adapter emits browser metadata with no domain or path.

The safe future integration is a separately authorized browser extension or managed browser integration that sends only approved navigation metadata to a local policy boundary. The agent would validate and correlate those events with the client-generated device-session UUID before using the existing `BackendClient` and `EventBuffer`.

This design does not use HTTPS interception, a man-in-the-middle proxy, a root certificate, packet decryption, cookies, browser passwords, authentication tokens, form contents, or credentials. Exact time-on-page must not be claimed until an extension can provide reliable start/end signals.