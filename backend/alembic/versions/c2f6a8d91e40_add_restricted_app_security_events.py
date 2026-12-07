"""Add restricted application policies and security events."""

from alembic import op
import sqlalchemy as sa


revision = "c2f6a8d91e40"
down_revision = "b7e34a9c1d20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "restricted_applications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("lab_id", sa.String(length=100), nullable=True),
        sa.Column("process_name", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["admin_accounts.admin_id"]),
        sa.ForeignKeyConstraint(["lab_id"], ["labs.lab_id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_restricted_applications_lab_id", "restricted_applications", ["lab_id"])
    op.create_index("ix_restricted_applications_process_name", "restricted_applications", ["process_name"])
    op.create_index(
        "ix_restricted_applications_lab_enabled",
        "restricted_applications",
        ["lab_id", "enabled"],
    )

    op.create_table(
        "security_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=100), nullable=False),
        sa.Column("lab_id", sa.String(length=100), nullable=True),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("subject_username", sa.String(length=255), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"]),
        sa.ForeignKeyConstraint(["lab_id"], ["labs.lab_id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_security_events_device_id", "security_events", ["device_id"])
    op.create_index("ix_security_events_lab_id", "security_events", ["lab_id"])
    op.create_index("ix_security_events_event_type", "security_events", ["event_type"])
    op.create_index("ix_security_events_occurred_at", "security_events", ["occurred_at"])
    op.create_index("ix_security_events_received_at", "security_events", ["received_at"])
    op.create_index(
        "ix_security_events_lab_occurred_at",
        "security_events",
        ["lab_id", "occurred_at"],
    )
    op.create_index(
        "ix_security_events_device_occurred_at",
        "security_events",
        ["device_id", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_security_events_device_occurred_at", table_name="security_events")
    op.drop_index("ix_security_events_lab_occurred_at", table_name="security_events")
    op.drop_index("ix_security_events_received_at", table_name="security_events")
    op.drop_index("ix_security_events_occurred_at", table_name="security_events")
    op.drop_index("ix_security_events_event_type", table_name="security_events")
    op.drop_index("ix_security_events_lab_id", table_name="security_events")
    op.drop_index("ix_security_events_device_id", table_name="security_events")
    op.drop_table("security_events")

    op.drop_index("ix_restricted_applications_lab_enabled", table_name="restricted_applications")
    op.drop_index("ix_restricted_applications_process_name", table_name="restricted_applications")
    op.drop_index("ix_restricted_applications_lab_id", table_name="restricted_applications")
    op.drop_table("restricted_applications")
