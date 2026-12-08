"""Webcam vision signals: per-lab opt-in and the latest derived state per workstation (never images)."""

from alembic import op
import sqlalchemy as sa

revision = "011_vision"
down_revision = "010_command_center"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("labs") as batch:
        batch.add_column(sa.Column("vision_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "workstation_vision_state",
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), primary_key=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("camera_status", sa.String(20), nullable=False),
        sa.Column("person_present", sa.Boolean(), nullable=True),
        sa.Column("people_count", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("model", sa.String(80), nullable=True),
        sa.Column("present_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("absent_since", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("workstation_vision_state")
    with op.batch_alter_table("labs") as batch:
        batch.drop_column("vision_enabled")
