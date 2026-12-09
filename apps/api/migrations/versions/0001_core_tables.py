"""core tables

Revision ID: 0001
Revises: 
Create Date: 2026-12-09 14:47:50.355310
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('core_modules',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('installed_version', sa.String(length=32), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('settings', postgresql.JSONB(), nullable=False),
    sa.Column('secrets', postgresql.JSONB(), nullable=False),
    sa.Column('health', sa.String(length=16), nullable=False),
    sa.Column('health_detail', sa.Text(), nullable=True),
    sa.Column('health_checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_core_modules'))
    )
    op.create_table('core_outbox',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('event_type', sa.String(length=80), nullable=False),
    sa.Column('payload', postgresql.JSONB(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('failed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_core_outbox')),
    sa.UniqueConstraint('event_id', name=op.f('uq_core_outbox_event_id'))
    )
    op.create_index(op.f('ix_core_outbox_delivered_at'), 'core_outbox', ['delivered_at'], unique=False)
    op.create_index(op.f('ix_core_outbox_event_type'), 'core_outbox', ['event_type'], unique=False)
    op.create_table('core_users',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('display_name', sa.String(length=120), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('color', sa.String(length=16), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_core_users')),
    sa.UniqueConstraint('username', name=op.f('uq_core_users_username'))
    )
    op.create_table('core_audit',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('target', sa.String(length=200), nullable=True),
    sa.Column('detail', postgresql.JSONB(), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['core_users.id'], name=op.f('fk_core_audit_actor_id_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_core_audit'))
    )
    op.create_index(op.f('ix_core_audit_action'), 'core_audit', ['action'], unique=False)
    op.create_index(op.f('ix_core_audit_at'), 'core_audit', ['at'], unique=False)
    op.create_table('core_sessions',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_agent', sa.String(length=300), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['core_users.id'], name=op.f('fk_core_sessions_user_id_core_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash', name=op.f('pk_core_sessions'))
    )
    op.create_index(op.f('ix_core_sessions_user_id'), 'core_sessions', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_core_sessions_user_id'), table_name='core_sessions')
    op.drop_table('core_sessions')
    op.drop_index(op.f('ix_core_audit_at'), table_name='core_audit')
    op.drop_index(op.f('ix_core_audit_action'), table_name='core_audit')
    op.drop_table('core_audit')
    op.drop_table('core_users')
    op.drop_index(op.f('ix_core_outbox_event_type'), table_name='core_outbox')
    op.drop_index(op.f('ix_core_outbox_delivered_at'), table_name='core_outbox')
    op.drop_table('core_outbox')
    op.drop_table('core_modules')
