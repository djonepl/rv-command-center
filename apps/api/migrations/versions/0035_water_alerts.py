"""Water alerts: a pause for them, and which fill announcements were made

Revision ID: 0035
Revises: 0034
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("water_state", sa.Column("alerts_paused_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("water_fills", sa.Column("notices", postgresql.JSONB(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("water_fills", "notices")
    op.drop_column("water_state", "alerts_paused_until")
