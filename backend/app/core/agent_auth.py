"""Workstation (agent) credential checks shared by every agent-facing endpoint.

Each enrolled workstation has its own secret in SMARTLAB_AGENT_TOKENS, a JSON object
mapping device id to token (at least 32 characters). The agent sends it in the
X-SmartLab-Agent-Token header.

Enforcement:
* strict whenever any token is configured, or SMARTLAB_ENV=production;
* always strict for a workstation enrolled through the dashboard (hashed credential in the database);
* open only for local development with no tokens configured.

Decommissioned workstations are always refused.
"""

import hashlib
import hmac
import json
import os
import secrets

from fastapi import HTTPException
from sqlalchemy.orm import Session

RESERVED_DEVICE_IDS = frozenset({"WEB_DASHBOARD"})
MIN_TOKEN_LENGTH = 32


def production() -> bool:
    return os.getenv("SMARTLAB_ENV", "development").strip().lower() == "production"


def configured_tokens() -> dict[str, str]:
    raw = os.getenv("SMARTLAB_AGENT_TOKENS", "").strip() or "{}"
    try:
        tokens = json.loads(raw)
    except ValueError:
        raise HTTPException(503, "Workstation credentials are unavailable.") from None
    if not isinstance(tokens, dict):
        raise HTTPException(503, "Workstation credentials are unavailable.")
    return {str(key): value for key, value in tokens.items() if isinstance(value, str)}


def enforcement_enabled() -> bool:
    return production() or bool(configured_tokens())


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(36)


def _device(db: Session | None, device_id: str):
    if db is None:
        return None
    from ..models.models import Device

    return db.get(Device, device_id)


def token_matches(device_id: str, presented: str | None, db: Session | None = None) -> bool:
    presented = presented or ""
    device = _device(db, device_id)
    if device is not None and device.decommissioned_at is not None:
        return False
    if device is not None and device.credential_hash:
        return len(presented) >= MIN_TOKEN_LENGTH and hmac.compare_digest(device.credential_hash, hash_token(presented))
    expected = configured_tokens().get(device_id, "")
    return len(expected) >= MIN_TOKEN_LENGTH and hmac.compare_digest(expected.encode(), presented.encode())


def check_agent_token(device_id: str, presented: str | None, db: Session | None = None) -> None:
    """Raise 401/403 unless the caller holds this workstation's credential."""
    if device_id in RESERVED_DEVICE_IDS:
        raise HTTPException(403, "This identity is reserved for the server.")
    device = _device(db, device_id)
    if device is not None and device.decommissioned_at is not None:
        raise HTTPException(403, "This workstation has been decommissioned.")
    if not enforcement_enabled() and not (device is not None and device.credential_hash):
        return
    if not token_matches(device_id, presented, db):
        raise HTTPException(401, "Invalid workstation credential.")
