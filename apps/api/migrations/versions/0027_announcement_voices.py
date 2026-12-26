"""announcements: which voice spoke each delivery, how it was generated and why it fell back

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-26 00:10:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None

TABLE = 'announcements_deliveries'


def upgrade() -> None:
    # All nullable and without defaults: existing rows stay as they are, and the table is not rewritten.
    op.add_column(TABLE, sa.Column('voice_requested', sa.String(length=16), nullable=True))
    op.add_column(TABLE, sa.Column('voice_used', sa.String(length=16), nullable=True))
    op.add_column(TABLE, sa.Column('voice_reason', sa.String(length=32), nullable=True))
    op.add_column(TABLE, sa.Column('voice_ms', sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column('voice_cached', sa.Boolean(), nullable=True))


def downgrade() -> None:
    for column in ('voice_cached', 'voice_ms', 'voice_reason', 'voice_used', 'voice_requested'):
        op.drop_column(TABLE, column)
