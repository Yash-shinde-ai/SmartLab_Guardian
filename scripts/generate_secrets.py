"""Generate a production backend .env with strong random secrets (task 37).

Usage:
    python scripts/generate_secrets.py --origin https://lab.example.edu --out deploy/backend.env
    python scripts/generate_secrets.py --browser-devices LAB1-PC01,LAB1-PC02   # browser-extension tokens

Workstation credentials are issued per PC from the dashboard (Enroll Workstations), so they are not generated here.
The file is written only if it does not exist yet, so existing secrets are never overwritten by accident.
"""

import argparse
import json
import secrets
import sys
from pathlib import Path


def build(origin: str, database_url: str, browser_devices: list[str]) -> str:
    from cryptography.fernet import Fernet

    browser = {device: secrets.token_urlsafe(36) for device in browser_devices}
    lines = [
        "# SmartLab Guardian backend - production settings. Keep this file private (chmod 600 / Administrators only).",
        "SMARTLAB_ENV=production",
        f"SMARTLAB_DATABASE_URL={database_url}",
        f"SMARTLAB_DASHBOARD_ORIGINS={origin}",
        "SMARTLAB_AGENT_TOKENS={}",
        f"SMARTLAB_BROWSER_TOKENS={json.dumps(browser, separators=(',', ':'))}",
        "SMARTLAB_BROWSER_HOSTS=",
        "",
        "# Encrypted backups: store a copy of SMARTLAB_BACKUP_KEY somewhere other than the backup disk.",
        f"SMARTLAB_BACKUP_KEY={Fernet.generate_key().decode()}",
        "SMARTLAB_BACKUP_DIR=backups",
        "SMARTLAB_BACKUP_INTERVAL_HOURS=24",
        "SMARTLAB_BACKUP_KEEP=30",
        "",
        "# Operations",
        "SMARTLAB_LOG_DIR=logs",
        "SMARTLAB_RAW_RETENTION_DAYS=14",
        "SMARTLAB_ALERT_WEBHOOK_URL=",
        "SMARTLAB_LATE_GRACE_MINUTES=10",
        "SMARTLAB_EXAM_ABSENCE_SECONDS=120",
        "SMARTLAB_AFTER_HOURS_ALERTS=0",
        "GEMINI_API_KEY=",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--origin", default="https://smartlab.local", help="HTTPS address the dashboard is opened from")
    parser.add_argument("--database-url", default="sqlite:///./smartlab.db")
    parser.add_argument("--browser-devices", default="", help="comma-separated device ids that run the browser extension")
    parser.add_argument("--out", help="write to this file instead of printing")
    args = parser.parse_args()
    if not args.origin.startswith("https://"):
        parser.error("--origin must start with https://")
    text = build(args.origin, args.database_url, [d.strip() for d in args.browser_devices.split(",") if d.strip()])
    if not args.out:
        sys.stdout.write(text)
        return 0
    path = Path(args.out)
    if path.exists():
        parser.error(f"{path} already exists; refusing to overwrite secrets")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    print(f"Wrote {path}. Restrict access to it and copy SMARTLAB_BACKUP_KEY to a safe place.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
