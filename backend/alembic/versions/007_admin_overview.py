"""Persist notification acknowledgements and widen workstation counters."""

from alembic import op
import sqlalchemy as sa

revision = "007_admin_overview"
down_revision = "006_browser_visits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_notification_acknowledgements",
        sa.Column("admin_id", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), primary_key=True),
        sa.Column("notification_id", sa.String(100), primary_key=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
    )
    # SQLite's INTEGER storage already supports signed 64-bit values.
    if op.get_context().dialect.name == "postgresql":
        inspector = sa.inspect(op.get_bind())
        cols = {col["name"]: col["type"] for col in inspector.get_columns("pc_telemetry")}
        for column in ("bytes_sent", "bytes_received"):
            col_type = cols.get(column)
            if col_type is not None and not isinstance(col_type, sa.BigInteger):
                op.alter_column("pc_telemetry", column, existing_type=sa.Integer(), type_=sa.BigInteger())


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        for column in ("bytes_sent", "bytes_received"):
            op.alter_column("pc_telemetry", column, existing_type=sa.BigInteger(), type_=sa.Integer())
    op.drop_table("admin_notification_acknowledgements")
