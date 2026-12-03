"""Alter pc_telemetry bytes_sent and bytes_received columns to BIGINT.

Safety note: Downgrading BIGINT back to signed 32-bit INTEGER must NOT be run
on databases where any pc_telemetry.bytes_sent or pc_telemetry.bytes_received
value exceeds 2,147,483,647, as PostgreSQL will fail with NumericValueOutOfRange.
Upgrade preserves all existing telemetry rows without altering or deleting data.
"""

from alembic import op
import sqlalchemy as sa


revision = "b4e2c8a1f3d7"
down_revision = "9c2d1e4f5a6b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Widen bytes_sent and bytes_received to 64-bit BIGINT while preserving all rows."""
    with op.batch_alter_table("pc_telemetry") as batch_op:
        batch_op.alter_column(
            "bytes_sent",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "bytes_received",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )


def downgrade() -> None:
    """Revert bytes_received and bytes_sent to signed 32-bit INTEGER.

    WARNING: Do NOT execute this downgrade if any row contains counter values
    greater than 2,147,483,647 (signed 32-bit INTEGER maximum).
    """
    with op.batch_alter_table("pc_telemetry") as batch_op:
        batch_op.alter_column(
            "bytes_received",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "bytes_sent",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
