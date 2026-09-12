"""Add Phase 5 schedules, policies, overrides, and decisions."""
from alembic import op
import sqlalchemy as sa

revision = "004_phase5_decision_engine"
down_revision = "003_admin_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("lab_schedules", sa.Column("schedule_id", sa.String(36), primary_key=True), sa.Column("lab_id", sa.String(100), nullable=False), sa.Column("schedule_name", sa.String(255), nullable=False), sa.Column("description", sa.String(1000)), sa.Column("weekday", sa.Integer), sa.Column("schedule_date", sa.Date), sa.Column("start_time", sa.Time, nullable=False), sa.Column("end_time", sa.Time, nullable=False), sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()))
    op.create_index("ix_lab_schedules_lab_id", "lab_schedules", ["lab_id"])
    op.create_table("monitoring_policies", sa.Column("policy_id", sa.String(36), primary_key=True), sa.Column("policy_name", sa.String(255), nullable=False), sa.Column("version", sa.Integer, nullable=False), sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False), sa.Column("effective_until", sa.DateTime(timezone=True)), sa.Column("idle_threshold_seconds", sa.Integer, nullable=False), sa.Column("minimum_confidence", sa.Float), sa.Column("warning_duration_seconds", sa.Integer, nullable=False, server_default="0"), sa.Column("allowed_shutdown_start", sa.Time), sa.Column("allowed_shutdown_end", sa.Time), sa.Column("protected_workloads", sa.String(2000), nullable=False, server_default=""), sa.Column("presence_required", sa.Boolean, nullable=False, server_default=sa.true()), sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()), sa.Column("created_by", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), nullable=False))
    op.create_table("workstation_overrides", sa.Column("override_id", sa.String(36), primary_key=True), sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False), sa.Column("admin_session_id", sa.String(36), sa.ForeignKey("admin_sessions.admin_session_id"), nullable=False), sa.Column("reason", sa.String(1000), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True), nullable=False), sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"))
    op.create_index("ix_workstation_overrides_device_id", "workstation_overrides", ["device_id"])
    op.create_table("decision_events", sa.Column("event_id", sa.String(36), primary_key=True), sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False), sa.Column("device_session_id", sa.String(36), sa.ForeignKey("device_sessions.session_id")), sa.Column("state", sa.String(40), nullable=False), sa.Column("decision", sa.String(40), nullable=False), sa.Column("reason", sa.String(2000), nullable=False), sa.Column("policy_id", sa.String(36), sa.ForeignKey("monitoring_policies.policy_id")), sa.Column("policy_version", sa.Integer), sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_decision_events_device_id", "decision_events", ["device_id"])
    op.create_index("ix_decision_events_device_session_id", "decision_events", ["device_session_id"])


def downgrade() -> None:
    op.drop_table("decision_events")
    op.drop_table("workstation_overrides")
    op.drop_table("monitoring_policies")
    op.drop_table("lab_schedules")