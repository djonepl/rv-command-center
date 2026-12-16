"""announcements: delivery queue and history, alert state, handled events

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-16 00:30:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('announcements_alert_state',
    sa.Column('alert_id', sa.Uuid(), nullable=False),
    sa.Column('destination_key', sa.String(length=32), nullable=False),
    sa.Column('alert_key', sa.String(length=160), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('first_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('repeats', sa.Integer(), nullable=False),
    sa.Column('recovery_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('alert_id', 'destination_key', name=op.f('pk_announcements_alert_state'))
    )
    op.create_index(op.f('ix_announcements_alert_state_alert_key'), 'announcements_alert_state', ['alert_key'], unique=False)
    op.create_table('announcements_events',
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('event_type', sa.String(length=64), nullable=False),
    sa.Column('processed_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('event_id', name=op.f('pk_announcements_events'))
    )
    op.create_index(op.f('ix_announcements_events_processed_at'), 'announcements_events', ['processed_at'], unique=False)
    op.create_table('announcements_deliveries',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('destination_key', sa.String(length=32), nullable=False),
    sa.Column('destination_name', sa.String(length=60), nullable=False),
    sa.Column('alert_id', sa.Uuid(), nullable=True),
    sa.Column('alert_key', sa.String(length=160), nullable=True),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('module', sa.String(length=64), nullable=True),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('priority', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('detail', sa.String(length=500), nullable=True),
    sa.Column('requested_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['requested_by'], ['core_users.id'], name=op.f('fk_announcements_deliveries_requested_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_announcements_deliveries'))
    )
    op.create_index(op.f('ix_announcements_deliveries_alert_id'), 'announcements_deliveries', ['alert_id'], unique=False)
    op.create_index(op.f('ix_announcements_deliveries_alert_key'), 'announcements_deliveries', ['alert_key'], unique=False)
    op.create_index(op.f('ix_announcements_deliveries_created_at'), 'announcements_deliveries', ['created_at'], unique=False)
    op.create_index(op.f('ix_announcements_deliveries_destination_key'), 'announcements_deliveries', ['destination_key'], unique=False)
    op.create_index(op.f('ix_announcements_deliveries_status'), 'announcements_deliveries', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_announcements_deliveries_status'), table_name='announcements_deliveries')
    op.drop_index(op.f('ix_announcements_deliveries_destination_key'), table_name='announcements_deliveries')
    op.drop_index(op.f('ix_announcements_deliveries_created_at'), table_name='announcements_deliveries')
    op.drop_index(op.f('ix_announcements_deliveries_alert_key'), table_name='announcements_deliveries')
    op.drop_index(op.f('ix_announcements_deliveries_alert_id'), table_name='announcements_deliveries')
    op.drop_table('announcements_deliveries')
    op.drop_index(op.f('ix_announcements_events_processed_at'), table_name='announcements_events')
    op.drop_table('announcements_events')
    op.drop_index(op.f('ix_announcements_alert_state_alert_key'), table_name='announcements_alert_state')
    op.drop_table('announcements_alert_state')
