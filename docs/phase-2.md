# Phase 2 Scope

This phase adds application metadata refinement, optional web metadata, optional file metadata, API-ready queries, and session correlation. It does not add authentication, screenshots, raw keystrokes, typed content, clipboard capture, file contents, camera, microphone, IoT, shutdown, AI/ML, notifications, or Windows Service installation.

FILE_OPEN is limited because the event-driven adapter does not observe reliable open events. URL monitoring is limited to browser-process metadata; a future authorized browser extension is the safe integration point for domain/path events.