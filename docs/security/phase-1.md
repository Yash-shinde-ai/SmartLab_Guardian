# Phase 1 Security Boundary

No credentials or tokens are stored in source or logs. Local HTTP is supported for development; production deployments must set an HTTPS backend URL and add device authentication in a later phase. The agent does not collect typed content or capture media.

Activity monitoring records only last user interaction and idle duration using Windows last-input state; it does not identify or store typed characters.
