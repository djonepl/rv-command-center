"""compass: dump and refill events (manual and inferred)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-15 02:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('compass_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('device_key', sa.String(length=32), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('from_pct', sa.Float(), nullable=True),
    sa.Column('to_pct', sa.Float(), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=False),
    sa.Column('dismissed', sa.Boolean(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['core_users.id'], name=op.f('fk_compass_events_created_by_core_users'),
                            ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_compass_events'))
    )
    op.create_index('ix_compass_events_device_key', 'compass_events', ['device_key'], unique=False)
    op.create_index('ux_compass_events_inferred', 'compass_events', ['device_key', 'kind', 'at', 'source'], unique=True)


def downgrade() -> None:
    op.drop_index('ux_compass_events_inferred', table_name='compass_events')
    op.drop_index('ix_compass_events_device_key', table_name='compass_events')
    op.drop_table('compass_events')
