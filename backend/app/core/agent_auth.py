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


def has_device_credential(device) -> bool:
    if device is None:
        return False
    return bool(getattr(device, "credential_hash", None) or getattr(device, "device_token_hash", None))


def token_matches(device_id: str, presented: str | None, db: Session | None = None) -> bool:
    presented = (presented or "").strip()
    device = _device(db, device_id)
    if device is not None and device.decommissioned_at is not None:
        return False
    if device is not None and has_device_credential(device):
        digest = hash_token(presented)
        for stored_hash in (getattr(device, "credential_hash", None), getattr(device, "device_token_hash", None)):
            if stored_hash and len(presented) >= MIN_TOKEN_LENGTH and hmac.compare_digest(stored_hash, digest):
                return True
        return False
    expected = configured_tokens().get(device_id, "")
    return len(expected) >= MIN_TOKEN_LENGTH and hmac.compare_digest(expected.encode(), presented.encode())


def check_agent_token(device_id: str | None, presented: str | None, db: Session | None = None) -> None:
    """Raise 401/403 unless the caller holds this workstation's credential."""
    normalized_id = (device_id or "").strip()
    if normalized_id.upper() in RESERVED_DEVICE_IDS:
        raise HTTPException(403, "This identity is reserved for the server.")
    if not normalized_id:
        raise HTTPException(401, "Invalid workstation credential.")
    device = _device(db, normalized_id)
    if device is not None and device.decommissioned_at is not None:
        raise HTTPException(403, "This workstation has been decommissioned.")
    if not enforcement_enabled() and not has_device_credential(device):
        return
    if not token_matches(normalized_id, presented, db):
        raise HTTPException(401, "Invalid workstation credential.")
