"""Add structured maintenance records and audit events."""
from alembic import op
import sqlalchemy as sa

revision = "7a4f3b2c1d90"
down_revision = "167392cf5922"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "maintenance_records",
        sa.Column("record_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=100), nullable=False),
        sa.Column("issue_description", sa.String(length=2000), nullable=False),
        sa.Column("maintenance_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action_taken", sa.String(length=2000), nullable=False),
        sa.Column("technician_identifier", sa.String(length=255), nullable=False),
        sa.Column("resolution_status", sa.String(length=50), nullable=False),
        sa.Column("next_maintenance_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"]),
        sa.PrimaryKeyConstraint("record_id"),
    )
    op.create_index("ix_maintenance_records_device_id", "maintenance_records", ["device_id"])

    op.create_table(
        "maintenance_audit_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("maintenance_record_id", sa.String(length=36), nullable=False),
        sa.Column("admin_id", sa.String(length=36), nullable=False),
        sa.Column("resource_lab_id", sa.String(length=100), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["maintenance_record_id"], ["maintenance_records.record_id"]),
        sa.ForeignKeyConstraint(["admin_id"], ["admin_accounts.admin_id"]),
        sa.ForeignKeyConstraint(["resource_lab_id"], ["labs.lab_id"]),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index("ix_maintenance_audit_events_maintenance_record_id", "maintenance_audit_events", ["maintenance_record_id"])
    op.create_index("ix_maintenance_audit_events_admin_id", "maintenance_audit_events", ["admin_id"])
    op.create_index("ix_maintenance_audit_events_resource_lab_id", "maintenance_audit_events", ["resource_lab_id"])


def downgrade() -> None:
    op.drop_index("ix_maintenance_audit_events_resource_lab_id", table_name="maintenance_audit_events")
    op.drop_index("ix_maintenance_audit_events_admin_id", table_name="maintenance_audit_events")
    op.drop_index("ix_maintenance_audit_events_maintenance_record_id", table_name="maintenance_audit_events")
    op.drop_table("maintenance_audit_events")
    op.drop_index("ix_maintenance_records_device_id", table_name="maintenance_records")
    op.drop_table("maintenance_records")
