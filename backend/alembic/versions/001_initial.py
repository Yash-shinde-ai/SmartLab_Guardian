"""Create the Phase 1 tables."""
from alembic import op
import sqlalchemy as sa

revision = "001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("devices", sa.Column("device_id", sa.String(100), primary_key=True), sa.Column("pc_number", sa.String(100), nullable=False), sa.Column("device_name", sa.String(255), nullable=False), sa.Column("lab_name", sa.String(255), nullable=False), sa.Column("last_seen_at", sa.DateTime(timezone=True)))
    op.create_table("device_sessions", sa.Column("session_id", sa.String(36), primary_key=True), sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False), sa.Column("mode", sa.String(50), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()), sa.Column("ended_at", sa.DateTime(timezone=True)), sa.Column("duration_seconds", sa.Float), sa.Column("status", sa.String(30), nullable=False, server_default="active"))
    op.create_index("ix_device_sessions_device_id", "device_sessions", ["device_id"])
    op.create_table("application_usage", sa.Column("id", sa.Integer, primary_key=True), sa.Column("event_id", sa.String(36), nullable=False, unique=True), sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False), sa.Column("device_session_id", sa.String(36), sa.ForeignKey("device_sessions.session_id")), sa.Column("process_name", sa.String(255), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ended_at", sa.DateTime(timezone=True)), sa.Column("duration_seconds", sa.Float))
    op.create_index("ix_application_usage_device_id", "application_usage", ["device_id"])
    op.create_table("pc_telemetry", sa.Column("id", sa.Integer, primary_key=True), sa.Column("event_id", sa.String(36), nullable=False, unique=True), sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False), sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False), sa.Column("cpu_percent", sa.Float, nullable=False), sa.Column("memory_percent", sa.Float, nullable=False), sa.Column("disk_percent", sa.Float, nullable=False), sa.Column("bytes_sent", sa.Integer, nullable=False), sa.Column("bytes_received", sa.Integer, nullable=False), sa.Column("uptime_seconds", sa.Float, nullable=False))
    op.create_index("ix_pc_telemetry_device_id", "pc_telemetry", ["device_id"])
    op.create_table("workstation_state_history", sa.Column("id", sa.Integer, primary_key=True), sa.Column("event_id", sa.String(36), nullable=False, unique=True), sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False), sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False), sa.Column("last_user_interaction", sa.Float), sa.Column("last_interaction", sa.Float), sa.Column("idle_seconds", sa.Float))
    op.create_index("ix_workstation_state_history_device_id", "workstation_state_history", ["device_id"])


def downgrade() -> None:
    op.drop_table("workstation_state_history")
    op.drop_table("pc_telemetry")
    op.drop_table("application_usage")
    op.drop_table("device_sessions")
    op.drop_table("devices")
