"""Refuse to start a production server with unsafe settings (task 37).

With SMARTLAB_ENV=production the API checks its configuration at startup and stops with a list of problems
instead of running half-secured. Generate good values with scripts/generate_secrets.py.
"""

import json
import os
from urllib.parse import urlsplit

from .agent_auth import MIN_TOKEN_LENGTH, production


def _tokens(name: str) -> tuple[dict, str | None]:
    raw = os.getenv(name, "").strip() or "{}"
    try:
        value = json.loads(raw)
    except ValueError:
        return {}, f"{name} is not valid JSON"
    return (value, None) if isinstance(value, dict) else ({}, f"{name} must be a JSON object")


def problems() -> list[str]:
    found: list[str] = []
    origins = [o.strip() for o in os.getenv("SMARTLAB_DASHBOARD_ORIGINS", "").split(",") if o.strip()]
    for origin in origins:
        if urlsplit(origin).scheme != "https":
            found.append(f"Dashboard origin {origin} must use https")
    for name in ("SMARTLAB_AGENT_TOKENS", "SMARTLAB_BROWSER_TOKENS"):
        tokens, error = _tokens(name)
        if error:
            found.append(error)
        weak = [device for device, token in tokens.items() if not isinstance(token, str) or len(token) < MIN_TOKEN_LENGTH]
        if weak:
            found.append(f"{name} has tokens shorter than {MIN_TOKEN_LENGTH} characters for: {', '.join(sorted(weak)[:5])}")
        if len(set(tokens.values())) < len(tokens):
            found.append(f"{name} reuses the same token for several devices; give each device its own")
    if os.getenv("SMARTLAB_BACKUP_DIR", "").strip() and not os.getenv("SMARTLAB_BACKUP_KEY", "").strip():
        found.append("SMARTLAB_BACKUP_DIR is set but SMARTLAB_BACKUP_KEY is missing")
    webhook = os.getenv("SMARTLAB_ALERT_WEBHOOK_URL", "").strip()
    if webhook and urlsplit(webhook).scheme != "https":
        found.append("SMARTLAB_ALERT_WEBHOOK_URL must use https")
    return found


def enforce() -> None:
    if not production():
        return
    issues = problems()
    if issues:
        raise RuntimeError("Unsafe production configuration:\n- " + "\n- ".join(issues))
