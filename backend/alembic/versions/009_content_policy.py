"""Per-lab content restrictions and richer workstation security events."""

from alembic import op
import sqlalchemy as sa

revision = "009_content_policy"
down_revision = "008_workstation_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("monitoring_policies") as batch:
        batch.add_column(sa.Column("restricted_applications", sa.String(2000), nullable=False, server_default=""))
        batch.add_column(sa.Column("restricted_domains", sa.String(2000), nullable=False, server_default=""))
        batch.add_column(sa.Column("enforce_restrictions", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("workstation_security_events") as batch:
        batch.add_column(sa.Column("severity", sa.String(16), nullable=False, server_default="INFO"))
        batch.add_column(sa.Column("windows_user", sa.String(100), nullable=True))
        batch.add_column(sa.Column("subject", sa.String(255), nullable=True))
        batch.add_column(sa.Column("action_taken", sa.String(40), nullable=True))
    op.create_index("ix_workstation_security_events_kind", "workstation_security_events", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_workstation_security_events_kind", "workstation_security_events")
    with op.batch_alter_table("workstation_security_events") as batch:
        for column in ("action_taken", "subject", "windows_user", "severity"):
            batch.drop_column(column)
    with op.batch_alter_table("monitoring_policies") as batch:
        for column in ("enforce_restrictions", "restricted_domains", "restricted_applications"):
            batch.drop_column(column)
