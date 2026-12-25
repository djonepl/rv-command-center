"""email_reports: messages (waiting, sent, failed) and schedules

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-25 03:34:07.223297
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('email_reports_schedules',
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('config', sa.String(length=80), nullable=False),
    sa.Column('active_since', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('kind', name=op.f('pk_email_reports_schedules'))
    )
    op.create_table('email_reports_messages',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('schedule_key', sa.String(length=80), nullable=True),
    sa.Column('subject', sa.String(length=300), nullable=False),
    sa.Column('html', sa.Text(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('recipients', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('last_error', sa.String(length=500), nullable=True),
    sa.Column('provider_id', sa.String(length=300), nullable=True),
    sa.Column('requested_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('queued_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['requested_by'], ['core_users.id'], name=op.f('fk_email_reports_messages_requested_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_email_reports_messages')),
    sa.UniqueConstraint('schedule_key', name=op.f('uq_email_reports_messages_schedule_key'))
    )
    op.create_index(op.f('ix_email_reports_messages_created_at'), 'email_reports_messages', ['created_at'], unique=False)
    op.create_index(op.f('ix_email_reports_messages_status'), 'email_reports_messages', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_email_reports_messages_status'), table_name='email_reports_messages')
    op.drop_index(op.f('ix_email_reports_messages_created_at'), table_name='email_reports_messages')
    op.drop_table('email_reports_messages')
    op.drop_table('email_reports_schedules')
