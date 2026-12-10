"""trips and stay coordinates

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 02:15:12.874929
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('trips_track_points',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('latitude', sa.Float(), nullable=False),
    sa.Column('longitude', sa.Float(), nullable=False),
    sa.Column('speed_kph', sa.Float(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_trips_track_points'))
    )
    op.create_index(op.f('ix_trips_track_points_observed_at'), 'trips_track_points', ['observed_at'], unique=False)
    op.create_table('trips_stops',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('latitude', sa.Float(), nullable=False),
    sa.Column('longitude', sa.Float(), nullable=False),
    sa.Column('arrived_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('departed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('stay_id', sa.Uuid(), nullable=True),
    sa.Column('address', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('extra', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['stay_id'], ['res_stays.id'], name=op.f('fk_trips_stops_stay_id_res_stays'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_trips_stops'))
    )
    op.create_index(op.f('ix_trips_stops_arrived_at'), 'trips_stops', ['arrived_at'], unique=False)
    op.add_column('res_stays', sa.Column('latitude', sa.Float(), nullable=True))
    op.add_column('res_stays', sa.Column('longitude', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('res_stays', 'longitude')
    op.drop_column('res_stays', 'latitude')
    op.drop_index(op.f('ix_trips_stops_arrived_at'), table_name='trips_stops')
    op.drop_table('trips_stops')
    op.drop_index(op.f('ix_trips_track_points_observed_at'), table_name='trips_track_points')
    op.drop_table('trips_track_points')
