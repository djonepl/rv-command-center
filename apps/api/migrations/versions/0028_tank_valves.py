"""compass: gray tanks whose valve is left open

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-26 02:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('compass_open_valves',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('device_key', sa.String(length=32), nullable=False),
    sa.Column('opened_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_by', sa.String(length=16), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_compass_open_valves'))
    )
    op.create_index('ix_compass_open_valves_device_key', 'compass_open_valves', ['device_key'], unique=False)
    # A tank is marked open at most once at a time.
    op.create_index('ux_compass_open_valves_open', 'compass_open_valves', ['device_key'], unique=True,
                    postgresql_where=sa.text('closed_at IS NULL'))


def downgrade() -> None:
    op.drop_table('compass_open_valves')
