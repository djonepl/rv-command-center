"""alerts: custom alert rules; dashboard: full-width cards

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-15 13:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None

JSON = postgresql.JSONB()


def upgrade() -> None:
    op.create_table('alert_rules',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('trigger', sa.String(length=16), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('entity_id', sa.String(length=255), nullable=True),
    sa.Column('operator', sa.String(length=16), nullable=False),
    sa.Column('value', sa.String(length=120), nullable=False),
    sa.Column('for_minutes', sa.Float(), nullable=False),
    sa.Column('modules', JSON, nullable=False),
    sa.Column('detail', sa.Text(), nullable=False),
    sa.Column('actions', JSON, nullable=False),
    sa.Column('cooldown_minutes', sa.Integer(), nullable=False),
    sa.Column('condition_since', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_fired_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', sa.Text(), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['core_users.id'], name=op.f('fk_alert_rules_created_by_core_users'),
                            ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_alert_rules'))
    )
    op.add_column('cc_layouts', sa.Column('wide', JSON, nullable=True))


def downgrade() -> None:
    op.drop_column('cc_layouts', 'wide')
    op.drop_table('alert_rules')
