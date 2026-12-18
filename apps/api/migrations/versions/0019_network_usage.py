"""network: data used per connection, hourly

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-18 13:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('network_usage_hours',
    sa.Column('hour', sa.DateTime(timezone=True), nullable=False),
    sa.Column('conn_key', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
    sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
    sa.Column('total_bytes', sa.BigInteger(), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.PrimaryKeyConstraint('hour', 'conn_key', name=op.f('pk_network_usage_hours'))
    )


def downgrade() -> None:
    op.drop_table('network_usage_hours')
