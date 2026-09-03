"""Add web and file activity metadata tables."""
from alembic import op
import sqlalchemy as sa

revision = "002_activity_monitoring"
down_revision = "001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("application_usage", sa.Column("application_name", sa.String(255), nullable=True))
    op.create_table(
        "web_activity",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False, unique=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("device_session_id", sa.String(36), sa.ForeignKey("device_sessions.session_id"), nullable=False),
        sa.Column("browser", sa.String(50), nullable=False),
        sa.Column("domain", sa.String(255)),
        sa.Column("url_path", sa.String(2048)),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_web_activity_event_id", "web_activity", ["event_id"])
    op.create_index("ix_web_activity_device_id", "web_activity", ["device_id"])
    op.create_index("ix_web_activity_device_session_id", "web_activity", ["device_session_id"])
    op.create_table(
        "file_activity",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False, unique=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("device_session_id", sa.String(36), sa.ForeignKey("device_sessions.session_id"), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("operation", sa.String(30), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_extension", sa.String(50), nullable=False),
        sa.Column("directory", sa.String(2048), nullable=False),
        sa.Column("process_name", sa.String(255)),
    )
    op.create_index("ix_file_activity_event_id", "file_activity", ["event_id"])
    op.create_index("ix_file_activity_device_id", "file_activity", ["device_id"])
    op.create_index("ix_file_activity_device_session_id", "file_activity", ["device_session_id"])


def downgrade() -> None:
    op.drop_table("file_activity")
    op.drop_table("web_activity")
    op.drop_column("application_usage", "application_name")