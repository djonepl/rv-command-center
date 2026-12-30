"""phone-only dashboard choices per person: favorite lights, hidden floor plan layers

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-30 15:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('cc_layouts', sa.Column('mobile', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('cc_layouts', 'mobile')
