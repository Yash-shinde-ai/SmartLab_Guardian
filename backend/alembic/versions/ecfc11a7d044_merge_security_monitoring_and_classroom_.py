"""merge_security_monitoring_and_classroom_deployment.

Revision ID: ecfc11a7d044
Revises: d4a9c2e6f713, 011_vision
"""
from alembic import op
import sqlalchemy as sa

revision = 'ecfc11a7d044'
down_revision = ('d4a9c2e6f713', '011_vision')
branch_labels = None
depends_on = None

def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
