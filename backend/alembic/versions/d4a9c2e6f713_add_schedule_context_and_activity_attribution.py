"""Add practical schedule context and persisted activity attribution."""

from alembic import op
import sqlalchemy as sa


revision = "d4a9c2e6f713"
down_revision = "c2f6a8d91e40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lab_schedule_contexts",
        sa.Column("schedule_id", sa.String(length=36), nullable=False),
        sa.Column("subject_name", sa.String(length=255), nullable=True),
        sa.Column("subject_ref", sa.String(length=100), nullable=True),
        sa.Column("batch_name", sa.String(length=255), nullable=True),
        sa.Column("batch_ref", sa.String(length=100), nullable=True),
        sa.Column("teacher_admin_id", sa.String(length=36), nullable=True),
        sa.Column("workstation_ids", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(
            ["schedule_id"],
            ["lab_schedules.schedule_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["teacher_admin_id"], ["admin_accounts.admin_id"]),
        sa.ForeignKeyConstraint(["created_by"], ["admin_accounts.admin_id"]),
        sa.PrimaryKeyConstraint("schedule_id"),
    )
    op.create_index("ix_lab_schedule_contexts_teacher_admin_id", "lab_schedule_contexts", ["teacher_admin_id"])
    op.create_index("ix_lab_schedule_contexts_created_by", "lab_schedule_contexts", ["created_by"])

    op.create_table(
        "activity_attributions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_type", sa.String(length=40), nullable=False),
        sa.Column("source_event_id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("device_id", sa.String(length=100), nullable=False),
        sa.Column("lab_id", sa.String(length=100), nullable=True),
        sa.Column("schedule_id", sa.String(length=36), nullable=True),
        sa.Column("schedule_name", sa.String(length=255), nullable=True),
        sa.Column("attribution_status", sa.String(length=50), nullable=False),
        sa.Column("subject_name", sa.String(length=255), nullable=True),
        sa.Column("subject_ref", sa.String(length=100), nullable=True),
        sa.Column("batch_name", sa.String(length=255), nullable=True),
        sa.Column("batch_ref", sa.String(length=100), nullable=True),
        sa.Column("teacher_admin_id", sa.String(length=36), nullable=True),
        sa.Column("subject_username", sa.String(length=255), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=True),
        sa.Column("alert_id", sa.String(length=36), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["alert_id"], ["alerts.alert_id"]),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"]),
        sa.ForeignKeyConstraint(["lab_id"], ["labs.lab_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_type", "source_event_id", name="uq_activity_attribution_source_event"),
    )
    op.create_index("ix_activity_attributions_event_type", "activity_attributions", ["event_type"])
    op.create_index("ix_activity_attributions_device_id", "activity_attributions", ["device_id"])
    op.create_index("ix_activity_attributions_lab_id", "activity_attributions", ["lab_id"])
    op.create_index(
        "ix_activity_attributions_attribution_status",
        "activity_attributions",
        ["attribution_status"],
    )
    op.create_index(
        "ix_activity_attributions_teacher_admin_id",
        "activity_attributions",
        ["teacher_admin_id"],
    )
    op.create_index("ix_activity_attributions_alert_id", "activity_attributions", ["alert_id"])
    op.create_index("ix_activity_attributions_occurred_at", "activity_attributions", ["occurred_at"])
    op.create_index(
        "ix_activity_attributions_lab_occurred_at",
        "activity_attributions",
        ["lab_id", "occurred_at"],
    )
    op.create_index(
        "ix_activity_attributions_device_occurred_at",
        "activity_attributions",
        ["device_id", "occurred_at"],
    )
    op.create_index(
        "ix_activity_attributions_schedule_occurred_at",
        "activity_attributions",
        ["schedule_id", "occurred_at"],
    )
    op.create_index(
        "ix_activity_attributions_teacher_occurred_at",
        "activity_attributions",
        ["teacher_admin_id", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_activity_attributions_teacher_occurred_at", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_schedule_occurred_at", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_device_occurred_at", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_lab_occurred_at", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_occurred_at", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_alert_id", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_teacher_admin_id", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_attribution_status", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_lab_id", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_device_id", table_name="activity_attributions")
    op.drop_index("ix_activity_attributions_event_type", table_name="activity_attributions")
    op.drop_table("activity_attributions")

    op.drop_index("ix_lab_schedule_contexts_created_by", table_name="lab_schedule_contexts")
    op.drop_index("ix_lab_schedule_contexts_teacher_admin_id", table_name="lab_schedule_contexts")
    op.drop_table("lab_schedule_contexts")
