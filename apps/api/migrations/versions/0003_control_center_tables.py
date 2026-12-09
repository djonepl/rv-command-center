"""control center tables

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 19:05:40.362774
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('cc_equipment',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('module', sa.String(length=64), nullable=False),
    sa.Column('config', postgresql.JSONB(), nullable=False),
    sa.Column('source_key', sa.String(length=200), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cc_equipment'))
    )
    op.create_index(op.f('ix_cc_equipment_module'), 'cc_equipment', ['module'], unique=False)
    op.create_table('cc_reading_history',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('entity_id', sa.String(length=100), nullable=False),
    sa.Column('value', sa.Float(), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cc_reading_history'))
    )
    op.create_index('ix_cc_reading_history_entity_time', 'cc_reading_history', ['entity_id', 'observed_at'], unique=False)
    op.create_table('cc_readings',
    sa.Column('entity_id', sa.String(length=100), nullable=False),
    sa.Column('module', sa.String(length=64), nullable=False),
    sa.Column('source', sa.String(length=64), nullable=False),
    sa.Column('value', postgresql.JSONB(), nullable=True),
    sa.Column('unit', sa.String(length=16), nullable=True),
    sa.Column('quality', sa.String(length=16), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('freshness_seconds', sa.Integer(), nullable=False),
    sa.Column('raw', postgresql.JSONB(), nullable=True),
    sa.PrimaryKeyConstraint('entity_id', name=op.f('pk_cc_readings'))
    )
    op.create_index(op.f('ix_cc_readings_module'), 'cc_readings', ['module'], unique=False)
    op.create_table('cc_alerts',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('key', sa.String(length=160), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('detail', sa.Text(), nullable=False),
    sa.Column('module', sa.String(length=64), nullable=False),
    sa.Column('entity_id', sa.String(length=100), nullable=True),
    sa.Column('raised_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('cleared_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('acknowledged_by', sa.Uuid(), nullable=True),
    sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['acknowledged_by'], ['core_users.id'], name=op.f('fk_cc_alerts_acknowledged_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cc_alerts'))
    )
    op.create_index(op.f('ix_cc_alerts_cleared_at'), 'cc_alerts', ['cleared_at'], unique=False)
    op.create_index(op.f('ix_cc_alerts_key'), 'cc_alerts', ['key'], unique=False)
    op.create_table('cc_layouts',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('order', postgresql.JSONB(), nullable=False),
    sa.Column('hidden', postgresql.JSONB(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['core_users.id'], name=op.f('fk_cc_layouts_user_id_core_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_cc_layouts'))
    )
    op.create_table('res_stays',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('site', sa.String(length=60), nullable=True),
    sa.Column('address', sa.String(length=300), nullable=True),
    sa.Column('arrival_date', sa.Date(), nullable=False),
    sa.Column('departure_date', sa.Date(), nullable=False),
    sa.Column('check_in_time', sa.Time(), nullable=True),
    sa.Column('check_out_time', sa.Time(), nullable=True),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('hookups', postgresql.JSONB(), nullable=False),
    sa.Column('confirmation', sa.String(length=80), nullable=True),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('extra', postgresql.JSONB(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['core_users.id'], name=op.f('fk_res_stays_created_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_res_stays'))
    )
    op.create_index(op.f('ix_res_stays_arrival_date'), 'res_stays', ['arrival_date'], unique=False)
    op.create_index(op.f('ix_res_stays_departure_date'), 'res_stays', ['departure_date'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_res_stays_departure_date'), table_name='res_stays')
    op.drop_index(op.f('ix_res_stays_arrival_date'), table_name='res_stays')
    op.drop_table('res_stays')
    op.drop_table('cc_layouts')
    op.drop_index(op.f('ix_cc_alerts_key'), table_name='cc_alerts')
    op.drop_index(op.f('ix_cc_alerts_cleared_at'), table_name='cc_alerts')
    op.drop_table('cc_alerts')
    op.drop_index(op.f('ix_cc_readings_module'), table_name='cc_readings')
    op.drop_table('cc_readings')
    op.drop_index('ix_cc_reading_history_entity_time', table_name='cc_reading_history')
    op.drop_table('cc_reading_history')
    op.drop_index(op.f('ix_cc_equipment_module'), table_name='cc_equipment')
    op.drop_table('cc_equipment')
