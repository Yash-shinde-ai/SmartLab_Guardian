# Typed Content Monitoring Decision

## Requirement

"Typed content monitoring" could mean collecting raw keyboard input or collecting safe, application-level activity metadata related to typing. Raw collection would include characters, words, and potentially passwords or credentials.

## Decision

Raw typed-content capture is intentionally not implemented because it would constitute keylogging and expose passwords, credentials, private messages, and other sensitive input. `SMARTLAB_TYPED_CONTENT_ENABLED` defaults to `false`, and configuration validation rejects attempts to enable it because no institutional authorization mechanism exists.

## Data Needed For Safer Alternatives

The monitoring objective can usually be served by active application sessions, browser/domain metadata from an authorized extension, idle/interaction state, and file-operation metadata. These alternatives do not require raw keystrokes. Exact typed text is not needed for the current operational monitoring layer.

## Approval Boundary

Any future content-level feature would require explicit institutional policy, informed notice, legal/privacy review, data minimization, retention rules, access controls, and a dedicated authorization mechanism. An environment variable alone is not sufficient authorization.

## Exclusions

This project will not collect raw keystrokes, typed sentences, password fields, passwords, clipboard contents, screenshots, or document contents.