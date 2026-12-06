"""Add workstation inventory metadata and soft decommissioning."""

from alembic import op
import sqlalchemy as sa


revision = "b7e34a9c1d20"
down_revision = "ea81c9d4b620"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "devices",
        sa.Column("hostname", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "devices",
        sa.Column("details", sa.String(length=1000), nullable=True),
    )
    op.add_column(
        "devices",
        sa.Column("decommissioned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_devices_decommissioned_at",
        "devices",
        ["decommissioned_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_devices_decommissioned_at", table_name="devices")
    op.drop_column("devices", "decommissioned_at")
    op.drop_column("devices", "details")
    op.drop_column("devices", "hostname")
