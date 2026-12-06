"""Add hashed one-time workstation enrollment challenges."""

from alembic import op
import sqlalchemy as sa


revision = "ea81c9d4b620"
down_revision = "f3a7c2d9e801"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workstation_enrollments",
        sa.Column("device_id", sa.String(length=100), nullable=False),
        sa.Column("lab_id", sa.String(length=100), nullable=False),
        sa.Column("enrollment_code_hash", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["admin_accounts.admin_id"]),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"]),
        sa.ForeignKeyConstraint(["lab_id"], ["labs.lab_id"]),
        sa.PrimaryKeyConstraint("device_id"),
    )
    op.create_index(
        "ix_workstation_enrollments_lab_id",
        "workstation_enrollments",
        ["lab_id"],
        unique=False,
    )
    op.create_index(
        "ix_workstation_enrollments_enrollment_code_hash",
        "workstation_enrollments",
        ["enrollment_code_hash"],
        unique=True,
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(
            sa.text(
                "LOCK TABLE workstation_enrollments, devices "
                "IN ACCESS EXCLUSIVE MODE"
            )
        )
    has_enrollments = connection.execute(
        sa.text("SELECT 1 FROM workstation_enrollments LIMIT 1")
    ).first()
    has_device_credentials = connection.execute(
        sa.text("SELECT 1 FROM devices WHERE device_token_hash IS NOT NULL LIMIT 1")
    ).first()
    if has_enrollments or has_device_credentials:
        raise RuntimeError(
            "Refusing downgrade while workstation enrollments or device credentials exist; "
            "use a compatible forward rollback or complete the approved recovery procedure."
        )
    op.drop_index("ix_workstation_enrollments_enrollment_code_hash", table_name="workstation_enrollments")
    op.drop_index("ix_workstation_enrollments_lab_id", table_name="workstation_enrollments")
    op.drop_table("workstation_enrollments")
