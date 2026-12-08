"""Store opted-in browser visits with their scheduled lab session."""

from alembic import op
import sqlalchemy as sa

revision = "006_browser_visits"
down_revision = "167392cf5922"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "browser_visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("lab_id", sa.String(100), nullable=False),
        sa.Column("schedule_id", sa.String(36), nullable=False),
        sa.Column("schedule_name", sa.String(255), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    for column in ("device_id", "lab_id", "recorded_at"):
        op.create_index(f"ix_browser_visits_{column}", "browser_visits", [column])


def downgrade() -> None:
    op.drop_table("browser_visits")
