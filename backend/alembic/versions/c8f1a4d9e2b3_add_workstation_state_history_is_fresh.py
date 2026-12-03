"""Add durable is_fresh column to workstation_state_history."""

from alembic import op
import sqlalchemy as sa


revision = "c8f1a4d9e2b3"
down_revision = "b4e2c8a1f3d7"
branch_labels = None
depends_on = None


def _is_offline() -> bool:
    return bool(op.get_context().as_sql)


def _assert_prerequisite_schema(inspector: sa.Inspector) -> dict[str, dict]:
    tables = set(inspector.get_table_names())
    if "alerts" not in tables:
        raise RuntimeError(
            "Inconsistent schema: expected 'alerts' table from revision 9c2d1e4f5a6b is missing"
        )

    tel_cols = {col["name"]: col for col in inspector.get_columns("pc_telemetry")}
    for col_name in ("bytes_sent", "bytes_received"):
        if col_name not in tel_cols or "BIGINT" not in str(tel_cols[col_name]["type"]).upper():
            raise RuntimeError(
                f"Inconsistent schema: pc_telemetry.{col_name} must be BIGINT from revision b4e2c8a1f3d7"
            )

    return {col["name"]: col for col in inspector.get_columns("workstation_state_history")}


def _apply_controlled_is_fresh_migration() -> None:
    """Add is_fresh nullable, conservatively backfill existing rows to FALSE,
    then enforce NOT NULL with server_default TRUE for new inserts."""
    with op.batch_alter_table("workstation_state_history") as batch_op:
        batch_op.add_column(sa.Column("is_fresh", sa.Boolean(), nullable=True))

    op.execute(sa.text("UPDATE workstation_state_history SET is_fresh = FALSE WHERE is_fresh IS NULL"))

    with op.batch_alter_table("workstation_state_history") as batch_op:
        batch_op.alter_column(
            "is_fresh",
            existing_type=sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        )


def upgrade() -> None:
    if _is_offline():
        _apply_controlled_is_fresh_migration()
        return

    inspector = sa.inspect(op.get_bind())
    wsh_cols = _assert_prerequisite_schema(inspector)
    if "is_fresh" not in wsh_cols:
        _apply_controlled_is_fresh_migration()
    else:
        col = wsh_cols["is_fresh"]
        if col.get("nullable", True) is not False or "BOOL" not in str(col["type"]).upper():
            raise RuntimeError(
                "Inconsistent schema: existing workstation_state_history.is_fresh does not match non-null Boolean"
            )


def downgrade() -> None:
    if _is_offline():
        with op.batch_alter_table("workstation_state_history") as batch_op:
            batch_op.drop_column("is_fresh")
        return

    inspector = sa.inspect(op.get_bind())
    wsh_cols = {col["name"] for col in inspector.get_columns("workstation_state_history")}
    if "is_fresh" in wsh_cols:
        with op.batch_alter_table("workstation_state_history") as batch_op:
            batch_op.drop_column("is_fresh")
