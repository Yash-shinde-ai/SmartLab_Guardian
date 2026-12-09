"""Extend web_activity, file_activity, and monitoring_policies for rich URL/duration/file monitoring.

Revision ID: c4e8a1b2f3d0
Revises: b9e5c2d1f4a0
Create Date: 2026-12-09
"""

from alembic import op
import sqlalchemy as sa


revision = "c4e8a1b2f3d0"
down_revision = "b9e5c2d1f4a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("web_activity") as batch:
        batch.alter_column("device_session_id", existing_type=sa.String(length=36), nullable=True)
        batch.add_column(sa.Column("visit_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("full_url", sa.String(length=2048), nullable=True))
        batch.add_column(sa.Column("page_title", sa.String(length=512), nullable=True))
        batch.add_column(
            sa.Column("event_type", sa.String(length=32), nullable=False, server_default="PAGE_VISIT")
        )
        batch.add_column(sa.Column("visit_started_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(
            sa.Column("active_duration_seconds", sa.Float(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("inactive_duration_seconds", sa.Float(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("idle_duration_seconds", sa.Float(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("total_duration_seconds", sa.Float(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("classification", sa.String(length=32), nullable=False, server_default="NEUTRAL")
        )
        batch.add_column(
            sa.Column("status", sa.String(length=24), nullable=False, server_default="RECORDED")
        )
        batch.add_column(sa.Column("subject_username", sa.String(length=120), nullable=True))
        batch.add_column(sa.Column("tab_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("window_id", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("collector", sa.String(length=32), nullable=False, server_default="agent_process")
        )

    op.create_index("ix_web_activity_visit_id", "web_activity", ["visit_id"], unique=True)
    op.create_index("ix_web_activity_device_ts", "web_activity", ["device_id", "timestamp"], unique=False)
    op.create_index("ix_web_activity_domain_ts", "web_activity", ["domain", "timestamp"], unique=False)

    with op.batch_alter_table("file_activity") as batch:
        batch.add_column(sa.Column("previous_file_name", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("previous_directory", sa.String(length=2048), nullable=True))
        batch.add_column(sa.Column("subject_username", sa.String(length=120), nullable=True))
        batch.add_column(
            sa.Column("source_mechanism", sa.String(length=32), nullable=False, server_default="watchdog_rdcw")
        )

    op.create_index("ix_file_activity_device_ts", "file_activity", ["device_id", "timestamp"], unique=False)
    op.create_index("ix_file_activity_op_ts", "file_activity", ["operation", "timestamp"], unique=False)

    with op.batch_alter_table("monitoring_policies") as batch:
        batch.add_column(
            sa.Column("capture_full_url", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch.add_column(
            sa.Column("privacy_excluded_domains", sa.String(length=2000), nullable=False, server_default="")
        )
        batch.add_column(
            sa.Column("web_retention_days", sa.Integer(), nullable=False, server_default="30")
        )
        batch.add_column(
            sa.Column("file_retention_days", sa.Integer(), nullable=False, server_default="30")
        )


def downgrade() -> None:
    with op.batch_alter_table("monitoring_policies") as batch:
        batch.drop_column("file_retention_days")
        batch.drop_column("web_retention_days")
        batch.drop_column("privacy_excluded_domains")
        batch.drop_column("capture_full_url")

    op.drop_index("ix_file_activity_op_ts", table_name="file_activity")
    op.drop_index("ix_file_activity_device_ts", table_name="file_activity")
    with op.batch_alter_table("file_activity") as batch:
        batch.drop_column("source_mechanism")
        batch.drop_column("subject_username")
        batch.drop_column("previous_directory")
        batch.drop_column("previous_file_name")

    op.drop_index("ix_web_activity_domain_ts", table_name="web_activity")
    op.drop_index("ix_web_activity_device_ts", table_name="web_activity")
    op.drop_index("ix_web_activity_visit_id", table_name="web_activity")
    with op.batch_alter_table("web_activity") as batch:
        batch.drop_column("collector")
        batch.drop_column("window_id")
        batch.drop_column("tab_id")
        batch.drop_column("subject_username")
        batch.drop_column("status")
        batch.drop_column("classification")
        batch.drop_column("total_duration_seconds")
        batch.drop_column("idle_duration_seconds")
        batch.drop_column("inactive_duration_seconds")
        batch.drop_column("active_duration_seconds")
        batch.drop_column("ended_at")
        batch.drop_column("last_activity_at")
        batch.drop_column("visit_started_at")
        batch.drop_column("event_type")
        batch.drop_column("page_title")
        batch.drop_column("full_url")
        batch.drop_column("visit_id")
        batch.alter_column("device_session_id", existing_type=sa.String(length=36), nullable=False)
