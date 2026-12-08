"""Enrollment credentials, remote commands and exam mode, class rosters (attendance), help requests, hourly usage rollups."""

from alembic import op
import sqlalchemy as sa

revision = "010_command_center"
down_revision = "009_content_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    device_cols = {col["name"] for col in inspector.get_columns("devices")}
    with op.batch_alter_table("devices") as batch:
        if "credential_hash" not in device_cols:
            batch.add_column(sa.Column("credential_hash", sa.String(64), nullable=True))
        if "enrolled_at" not in device_cols:
            batch.add_column(sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True))
        if "decommissioned_at" not in device_cols:
            batch.add_column(sa.Column("decommissioned_at", sa.DateTime(timezone=True), nullable=True))
        if "agent_version" not in device_cols:
            batch.add_column(sa.Column("agent_version", sa.String(40), nullable=True))
    with op.batch_alter_table("labs") as batch:
        batch.add_column(sa.Column("exam_mode", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("exam_started_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("exam_restricted_applications", sa.String(2000), nullable=False, server_default=""))
        batch.add_column(sa.Column("exam_restricted_domains", sa.String(2000), nullable=False, server_default=""))
        batch.add_column(sa.Column("exam_started_by", sa.String(36), nullable=True))
    op.create_table(
        "workstation_commands",
        sa.Column("command_id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False, index=True),
        sa.Column("batch_id", sa.String(36), nullable=False, index=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("message", sa.String(500), nullable=True),
        sa.Column("issued_by", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.String(255), nullable=True),
    )
    op.create_table(
        "workstation_hourly_usage",
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), primary_key=True),
        sa.Column("hour_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("telemetry_samples", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cpu_total", sa.Float(), nullable=False, server_default="0"),
        sa.Column("cpu_max", sa.Float(), nullable=False, server_default="0"),
        sa.Column("memory_total", sa.Float(), nullable=False, server_default="0"),
        sa.Column("activity_samples", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("active_samples", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_workstation_hourly_usage_hour", "workstation_hourly_usage", ["hour_start"])
    op.create_table(
        "roster_entries",
        sa.Column("schedule_id", sa.String(36), sa.ForeignKey("lab_schedules.schedule_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("windows_user", sa.String(100), primary_key=True),
        sa.Column("display_name", sa.String(255), nullable=True),
    )
    op.create_table(
        "help_requests",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False, index=True),
        sa.Column("windows_user", sa.String(100), nullable=True),
        sa.Column("message", sa.String(200), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )

def downgrade() -> None:
    op.drop_table("help_requests")
    op.drop_table("roster_entries")
    op.drop_index("ix_workstation_hourly_usage_hour", "workstation_hourly_usage")
    op.drop_table("workstation_hourly_usage")
    op.drop_table("workstation_commands")
    with op.batch_alter_table("labs") as batch:
        for column in ("exam_started_by", "exam_restricted_domains", "exam_restricted_applications", "exam_started_at", "exam_mode"):
            batch.drop_column(column)
    device_cols = {col["name"] for col in sa.inspect(op.get_bind()).get_columns("devices")}
    with op.batch_alter_table("devices") as batch:
        for column in ("agent_version", "decommissioned_at", "enrolled_at", "credential_hash"):
            if column in device_cols:
                batch.drop_column(column)
