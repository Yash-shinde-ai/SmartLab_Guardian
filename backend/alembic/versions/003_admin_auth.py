"""Add administrator authentication and access auditing."""
from alembic import op
import sqlalchemy as sa

revision = "003_admin_auth"
down_revision = "002_activity_monitoring"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_accounts",
        sa.Column("admin_id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(150), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(512), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_admin_accounts_username", "admin_accounts", ["username"])
    op.create_table(
        "admin_sessions",
        sa.Column("admin_session_id", sa.String(36), primary_key=True),
        sa.Column("admin_id", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), nullable=False),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
    )
    op.create_index("ix_admin_sessions_admin_id", "admin_sessions", ["admin_id"])
    op.create_index("ix_admin_sessions_device_id", "admin_sessions", ["device_id"])
    op.create_index("ix_admin_sessions_token_hash", "admin_sessions", ["token_hash"])
    op.create_table(
        "admin_access_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(100), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("pc_number", sa.String(100), nullable=False),
        sa.Column("lab_name", sa.String(255), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("authorization_completed_at", sa.DateTime(timezone=True)),
        sa.Column("admin_id", sa.String(36), sa.ForeignKey("admin_accounts.admin_id")),
        sa.Column("role", sa.String(30)),
    )
    op.create_index("ix_admin_access_events_device_id", "admin_access_events", ["device_id"])


def downgrade() -> None:
    op.drop_table("admin_access_events")
    op.drop_table("admin_sessions")
    op.drop_table("admin_accounts")