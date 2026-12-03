"""Allow WEB_DASHBOARD portal identity without device FK row and add persistent auth_failure_records."""

from alembic import op
import sqlalchemy as sa


revision = "d2e7b1a9c401"
down_revision = "c8f1a4d9e2b3"
branch_labels = None
depends_on = None


def _is_offline() -> bool:
    return bool(op.get_context().as_sql)


def _assert_prerequisite_schema(inspector: sa.Inspector) -> set[str]:
    tables = set(inspector.get_table_names())
    for required in ("admin_sessions", "admin_access_events", "workstation_state_history"):
        if required not in tables:
            raise RuntimeError(f"Inconsistent schema: required table '{required}' is missing")
    wsh_cols = {col["name"] for col in inspector.get_columns("workstation_state_history")}
    if "is_fresh" not in wsh_cols:
        raise RuntimeError(
            "Inconsistent schema: workstation_state_history.is_fresh from revision c8f1a4d9e2b3 is missing"
        )
    return tables


def _apply_upgrade(tables: set[str] | None = None, existing_cols: dict[str, set[str]] | None = None) -> None:
    session_cols = existing_cols.get("admin_sessions", set()) if existing_cols else set()
    event_cols = existing_cols.get("admin_access_events", set()) if existing_cols else set()

    with op.batch_alter_table("admin_sessions") as batch_op:
        batch_op.alter_column(
            "device_id",
            existing_type=sa.String(100),
            nullable=True,
        )
        if "client_identity" not in session_cols:
            batch_op.add_column(
                sa.Column("client_identity", sa.String(100), nullable=False, server_default="WORKSTATION")
            )

    op.execute(
        sa.text(
            "UPDATE admin_sessions SET client_identity = COALESCE(device_id, 'WEB_DASHBOARD') "
            "WHERE client_identity = 'WORKSTATION'"
        )
    )

    with op.batch_alter_table("admin_access_events") as batch_op:
        batch_op.alter_column(
            "device_id",
            existing_type=sa.String(100),
            nullable=True,
        )
        if "client_identity" not in event_cols:
            batch_op.add_column(
                sa.Column("client_identity", sa.String(100), nullable=False, server_default="WORKSTATION")
            )

    op.execute(
        sa.text(
            "UPDATE admin_access_events SET client_identity = COALESCE(device_id, 'WEB_DASHBOARD') "
            "WHERE client_identity = 'WORKSTATION'"
        )
    )

    if tables is None or "auth_failure_records" not in tables:
        op.create_table(
            "auth_failure_records",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("username", sa.String(150), nullable=False),
            sa.Column("client_ip", sa.String(64), nullable=False),
            sa.Column("client_identity", sa.String(100), nullable=False),
            sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_auth_failure_records_username", "auth_failure_records", ["username"])
        op.create_index("ix_auth_failure_records_client_ip", "auth_failure_records", ["client_ip"])
        op.create_index("ix_auth_failure_records_failed_at", "auth_failure_records", ["failed_at"])
        op.create_index(
            "ix_auth_failure_records_username_failed_at",
            "auth_failure_records",
            ["username", "failed_at"],
        )
        op.create_index(
            "ix_auth_failure_records_client_ip_failed_at",
            "auth_failure_records",
            ["client_ip", "failed_at"],
        )


def upgrade() -> None:
    if _is_offline():
        _apply_upgrade()
        return

    inspector = sa.inspect(op.get_bind())
    tables = _assert_prerequisite_schema(inspector)
    existing_cols = {
        "admin_sessions": {c["name"] for c in inspector.get_columns("admin_sessions")},
        "admin_access_events": {c["name"] for c in inspector.get_columns("admin_access_events")},
    }
    _apply_upgrade(tables=tables, existing_cols=existing_cols)


def downgrade() -> None:
    if _is_offline():
        for idx_name in (
            "ix_auth_failure_records_client_ip_failed_at",
            "ix_auth_failure_records_username_failed_at",
            "ix_auth_failure_records_failed_at",
            "ix_auth_failure_records_client_ip",
            "ix_auth_failure_records_username",
        ):
            op.drop_index(idx_name, table_name="auth_failure_records")
        op.drop_table("auth_failure_records")
        with op.batch_alter_table("admin_access_events") as batch_op:
            batch_op.drop_column("client_identity")
            batch_op.alter_column("device_id", existing_type=sa.String(100), nullable=False)
        with op.batch_alter_table("admin_sessions") as batch_op:
            batch_op.drop_column("client_identity")
            batch_op.alter_column("device_id", existing_type=sa.String(100), nullable=False)
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # Guard against silent data loss if WEB_DASHBOARD (NULL device_id) rows exist.
    null_events = bind.execute(sa.text("SELECT COUNT(*) FROM admin_access_events WHERE device_id IS NULL")).scalar_one()
    null_sessions = bind.execute(sa.text("SELECT COUNT(*) FROM admin_sessions WHERE device_id IS NULL")).scalar_one()
    if null_events or null_sessions:
        raise RuntimeError(
            "Cannot downgrade d2e7b1a9c401 while admin_access_events or admin_sessions rows have NULL device_id "
            f"(events={null_events}, sessions={null_sessions})"
        )

    if "auth_failure_records" in tables:
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("auth_failure_records")}
        for idx_name in (
            "ix_auth_failure_records_client_ip_failed_at",
            "ix_auth_failure_records_username_failed_at",
            "ix_auth_failure_records_failed_at",
            "ix_auth_failure_records_client_ip",
            "ix_auth_failure_records_username",
        ):
            if idx_name in existing_indexes:
                op.drop_index(idx_name, table_name="auth_failure_records")
        op.drop_table("auth_failure_records")

    event_cols = {c["name"] for c in inspector.get_columns("admin_access_events")}
    with op.batch_alter_table("admin_access_events") as batch_op:
        if "client_identity" in event_cols:
            batch_op.drop_column("client_identity")
        batch_op.alter_column("device_id", existing_type=sa.String(100), nullable=False)

    session_cols = {c["name"] for c in inspector.get_columns("admin_sessions")}
    with op.batch_alter_table("admin_sessions") as batch_op:
        if "client_identity" in session_cols:
            batch_op.drop_column("client_identity")
        batch_op.alter_column("device_id", existing_type=sa.String(100), nullable=False)
