"""Logging and alerting for running the backend unattended.

* Rotating log files: SMARTLAB_LOG_DIR (default ./logs), 10 MB x 10 files, plus the console.
* Webhook alerts: set SMARTLAB_ALERT_WEBHOOK_URL (Slack/Teams/Discord/any JSON endpoint). HIGH security events and
  server errors are posted in the background with a per-key cooldown, so an incident never floods the channel and
  a slow webhook never slows the API.
"""

import logging
import os
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx

logger = logging.getLogger("smartlab")
_cooldown: dict[str, float] = {}
_lock = threading.Lock()
COOLDOWN_SECONDS = 300
_configured = False


def configure_logging() -> None:
    global _configured
    if _configured:
        return
    _configured = True
    level = os.getenv("SMARTLAB_LOG_LEVEL", "INFO").upper()
    root = logging.getLogger("smartlab")
    root.setLevel(level)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    directory = Path(os.getenv("SMARTLAB_LOG_DIR", "logs"))
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(directory / "backend.log", maxBytes=10_000_000, backupCount=10, encoding="utf-8")
        handler.setFormatter(formatter)
        root.addHandler(handler)
    except OSError as exc:  # read-only disk: keep running with console logging
        logging.getLogger(__name__).warning("File logging disabled: %s", exc)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root.addHandler(console)


def webhook_url() -> str:
    return os.getenv("SMARTLAB_ALERT_WEBHOOK_URL", "").strip()


def _post(url: str, text: str) -> None:
    try:
        # "text" is understood by Slack, Teams incoming webhooks and most chat bridges; "content" by Discord.
        httpx.post(url, json={"text": text, "content": text}, timeout=5.0)
    except httpx.HTTPError as exc:
        logger.warning("Alert webhook failed: %s", exc)


def notify(key: str, text: str, *, sync: bool = False) -> bool:
    """Send an alert unless the same key fired within the cooldown. Returns True when an alert was queued."""
    url = webhook_url()
    if not url.startswith(("https://", "http://")):
        return False
    now = time.monotonic()
    with _lock:
        if now - _cooldown.get(key, -COOLDOWN_SECONDS) < COOLDOWN_SECONDS:
            return False
        _cooldown[key] = now
    message = f"[SmartLab Guardian] {text}"[:1900]
    if sync:
        _post(url, message)
    else:
        threading.Thread(target=_post, args=(url, message), name="smartlab-alert", daemon=True).start()
    return True
