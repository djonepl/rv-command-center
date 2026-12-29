"""water meter: intake ledger, sessions, hourly and daily totals

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-29 21:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table('water_state',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tracking_since', TS, nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('data', JSONB, nullable=False),
    sa.Column('updated_at', TS, server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_water_state'))
    )
    op.create_table('water_sessions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('started_at', TS, nullable=False),
    sa.Column('ended_at', TS, nullable=True),
    sa.Column('start_known', sa.Boolean(), nullable=False),
    sa.Column('end_known', sa.Boolean(), nullable=False),
    sa.Column('gallons', sa.Float(), nullable=True),
    sa.Column('basis', sa.String(length=16), nullable=False),
    sa.Column('peak_gpm', sa.Float(), nullable=False),
    sa.Column('flow_seconds', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_water_sessions'))
    )
    op.create_index(op.f('ix_water_sessions_started_at'), 'water_sessions', ['started_at'], unique=False)
    op.create_table('water_intake',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('start_at', TS, nullable=False),
    sa.Column('end_at', TS, nullable=False),
    sa.Column('gallons', sa.Float(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('precision', sa.String(length=8), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=True),
    sa.Column('counter_from', sa.Float(), nullable=False),
    sa.Column('counter_to', sa.Float(), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['water_sessions.id'], name=op.f('fk_water_intake_session_id_water_sessions'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_water_intake'))
    )
    for col in ('start_at', 'end_at', 'session_id'):
        op.create_index(op.f(f'ix_water_intake_{col}'), 'water_intake', [col], unique=False)
    op.create_table('water_hourly',
    sa.Column('hour', TS, nullable=False),
    sa.Column('gallons', sa.Float(), nullable=False),
    sa.Column('peak_gpm', sa.Float(), nullable=False),
    sa.Column('flow_seconds', sa.Float(), nullable=False),
    sa.Column('covered_seconds', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('hour', name=op.f('pk_water_hourly'))
    )
    op.create_table('water_daily',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('gallons', sa.Float(), nullable=False),
    sa.Column('late_gallons', sa.Float(), nullable=False),
    sa.Column('peak_gpm', sa.Float(), nullable=False),
    sa.Column('covered_seconds', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('day', name=op.f('pk_water_daily'))
    )
    op.create_table('water_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('at', TS, nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('detail', JSONB, nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_water_events'))
    )
    op.create_index(op.f('ix_water_events_at'), 'water_events', ['at'], unique=False)


def downgrade() -> None:
    op.drop_table('water_events')
    op.drop_table('water_daily')
    op.drop_table('water_hourly')
    op.drop_table('water_intake')
    op.drop_table('water_sessions')
    op.drop_table('water_state')
