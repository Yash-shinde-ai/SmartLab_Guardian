"""Record authenticated workstation security events."""

from alembic import op
import sqlalchemy as sa

revision = "008_workstation_security"
down_revision = "007_admin_overview"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workstation_security_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("detail", sa.String(255), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workstation_security_events_device_id", "workstation_security_events", ["device_id"])
    op.create_index("ix_workstation_security_events_recorded_at", "workstation_security_events", ["recorded_at"])


def downgrade() -> None:
    op.drop_table("workstation_security_events")
