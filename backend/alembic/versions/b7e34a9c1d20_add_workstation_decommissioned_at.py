"""Add workstation inventory metadata and soft decommissioning."""

from alembic import op
import sqlalchemy as sa


revision = "b7e34a9c1d20"
down_revision = "ea81c9d4b620"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    device_cols = {col["name"] for col in inspector.get_columns("devices")}
    device_indexes = {idx["name"] for idx in inspector.get_indexes("devices")}
    if "hostname" not in device_cols:
        op.add_column(
            "devices",
            sa.Column("hostname", sa.String(length=255), nullable=True),
        )
    if "details" not in device_cols:
        op.add_column(
            "devices",
            sa.Column("details", sa.String(length=1000), nullable=True),
        )
    if "decommissioned_at" not in device_cols:
        op.add_column(
            "devices",
            sa.Column("decommissioned_at", sa.DateTime(timezone=True), nullable=True),
        )
    if "ix_devices_decommissioned_at" not in device_indexes:
        op.create_index(
            "ix_devices_decommissioned_at",
            "devices",
            ["decommissioned_at"],
            unique=False,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    device_cols = {col["name"] for col in inspector.get_columns("devices")}
    device_indexes = {idx["name"] for idx in inspector.get_indexes("devices")}
    if "ix_devices_decommissioned_at" in device_indexes:
        op.drop_index("ix_devices_decommissioned_at", table_name="devices")
    if "decommissioned_at" in device_cols:
        op.drop_column("devices", "decommissioned_at")
    if "details" in device_cols:
        op.drop_column("devices", "details")
    if "hostname" in device_cols:
        op.drop_column("devices", "hostname")
