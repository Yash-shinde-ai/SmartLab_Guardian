"""Add hashed device authentication credentials."""

from alembic import op
import sqlalchemy as sa


revision = "f3a7c2d9e801"
down_revision = "d2e7b1a9c401"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add device credential columns without backfilling or storing raw tokens."""
    with op.batch_alter_table("devices") as batch_op:
        batch_op.add_column(
            sa.Column("device_token_hash", sa.String(length=64), nullable=True)
        )
        batch_op.add_column(
            sa.Column("device_token_created_at", sa.DateTime(timezone=True), nullable=True)
        )

    op.create_index(
        "ix_devices_device_token_hash",
        "devices",
        ["device_token_hash"],
        unique=True,
    )


def downgrade() -> None:
    """Remove only the device credential columns and their unique index."""
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(sa.text("LOCK TABLE devices IN ACCESS EXCLUSIVE MODE"))
    has_device_credentials = connection.execute(
        sa.text(
            "SELECT 1 FROM devices "
            "WHERE device_token_hash IS NOT NULL OR device_token_created_at IS NOT NULL LIMIT 1"
        )
    ).first()
    if has_device_credentials:
        raise RuntimeError(
            "Refusing downgrade while device credentials exist; "
            "use a compatible forward rollback or complete the approved recovery procedure."
        )
    op.drop_index("ix_devices_device_token_hash", table_name="devices")

    with op.batch_alter_table("devices") as batch_op:
        batch_op.drop_column("device_token_created_at")
        batch_op.drop_column("device_token_hash")
