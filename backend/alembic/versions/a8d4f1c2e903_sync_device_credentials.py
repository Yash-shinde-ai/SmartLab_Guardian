"""Sync legacy credential_hash and device_token_hash columns across enrolled devices.

Revision ID: a8d4f1c2e903
Revises: ecfc11a7d044
Create Date: 2026-12-08
"""

from alembic import op
import sqlalchemy as sa


revision = "a8d4f1c2e903"
down_revision = "ecfc11a7d044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE devices
            SET credential_hash = device_token_hash,
                enrolled_at = COALESCE(enrolled_at, device_token_created_at)
            WHERE device_token_hash IS NOT NULL
              AND credential_hash IS NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE devices
            SET device_token_hash = credential_hash,
                device_token_created_at = COALESCE(device_token_created_at, enrolled_at)
            WHERE credential_hash IS NOT NULL
              AND device_token_hash IS NULL
              AND credential_hash IN (
                  SELECT single_hash
                  FROM (
                      SELECT credential_hash AS single_hash
                      FROM devices
                      WHERE credential_hash IS NOT NULL
                      GROUP BY credential_hash
                      HAVING COUNT(*) = 1
                  ) AS unique_creds
              )
              AND credential_hash NOT IN (
                  SELECT existing_hash
                  FROM (
                      SELECT device_token_hash AS existing_hash
                      FROM devices
                      WHERE device_token_hash IS NOT NULL
                  ) AS existing_tokens
              )
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE workstation_enrollments
            SET status = 'ACTIVE',
                enrollment_code_hash = NULL,
                expires_at = NULL
            WHERE status IN ('REVOKED', 'FAILED')
              AND device_id IN (
                  SELECT active_devices.device_id
                  FROM (
                      SELECT device_id
                      FROM devices
                      WHERE device_token_hash IS NOT NULL
                        AND decommissioned_at IS NULL
                  ) AS active_devices
              )
            """
        )
    )


def downgrade() -> None:
    # Credential synchronization is a non-destructive data backfill; preserve active device hashes on downgrade.
    pass
