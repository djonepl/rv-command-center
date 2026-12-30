"""Awnings: choose which measured cycles count, and remember what a travel time was made from

Revision ID: 0040
Revises: 0039
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("awning_calibration_cycles", sa.Column("choice", sa.String(8), nullable=False, server_default="auto"))
    op.add_column("awning_profiles", sa.Column("detail", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))


def downgrade() -> None:
    op.drop_column("awning_profiles", "detail")
    op.drop_column("awning_calibration_cycles", "choice")
