"""water sessions: cross-check readings, category and note

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-29 23:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('water_sessions', sa.Column('meter_gallons', sa.Float(), nullable=True))
    op.add_column('water_sessions', sa.Column('flow_gallons', sa.Float(), nullable=True))
    op.add_column('water_sessions', sa.Column('category', sa.String(length=24), nullable=True))
    op.add_column('water_sessions', sa.Column('note', sa.String(length=500), server_default='', nullable=False))


def downgrade() -> None:
    for col in ('note', 'category', 'flow_gallons', 'meter_gallons'):
        op.drop_column('water_sessions', col)
