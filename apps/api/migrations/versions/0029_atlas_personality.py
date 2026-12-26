"""atlas: personality templates, activity, family, event types, OpenAI spending; announcements: reworded messages

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-26 16:00:00
"""
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None

DELIVERIES = 'announcements_deliveries'
JSON = sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')
WHEN = sa.DateTime(timezone=True)

# The household this RV belongs to, as asked for on 2026-12-26. Entered once; everything can be edited or deleted
# under Settings > Atlas > Family profiles.
FAMILY = [('Lukas', 'adult'), ('Erica', 'adult'), ('Oliver', 'child'), ('Owen', 'child'), ('Phoebe', 'pet'), ('Memphis', 'pet')]


def upgrade() -> None:
    # Nullable and without defaults: existing rows stay as they are, and the table is not rewritten.
    op.add_column(DELIVERIES, sa.Column('original_message', sa.Text(), nullable=True))
    op.add_column(DELIVERIES, sa.Column('speech_text', sa.Text(), nullable=True))
    op.add_column(DELIVERIES, sa.Column('wording_id', sa.Uuid(), nullable=True))
    op.create_table('atlas_ai_requests',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('at', WHEN, nullable=False),
    sa.Column('month', sa.String(length=7), nullable=False),
    sa.Column('day', sa.String(length=10), nullable=False),
    sa.Column('model', sa.String(length=80), nullable=False),
    sa.Column('event_id', sa.String(length=80), nullable=False),
    sa.Column('trigger', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('reserved_usd', sa.Numeric(precision=12, scale=6), nullable=False),
    sa.Column('cost_usd', sa.Numeric(precision=12, scale=6), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('templates', sa.Integer(), nullable=False),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('finished_at', WHEN, nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_atlas_ai_requests'))
    )
    op.create_index('ix_atlas_ai_requests_month', 'atlas_ai_requests', ['month'], unique=False)
    op.create_table('atlas_event_types',
    sa.Column('id', sa.String(length=80), nullable=False),
    sa.Column('parent', sa.String(length=80), nullable=False),
    sa.Column('label', sa.String(length=160), nullable=False),
    sa.Column('private', sa.Boolean(), nullable=False),
    sa.Column('first_seen_at', WHEN, nullable=False),
    sa.Column('last_seen_at', WHEN, nullable=False),
    sa.Column('seen', sa.Integer(), nullable=False),
    sa.Column('generate_after', WHEN, nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_atlas_event_types'))
    )
    op.create_table('atlas_family',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('spoken_name', sa.String(length=60), nullable=False),
    sa.Column('pronunciation', sa.String(length=80), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('relationship', sa.String(length=60), nullable=False),
    sa.Column('language', sa.String(length=8), nullable=False),
    sa.Column('preferences', JSON, nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('created_at', WHEN, server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', WHEN, server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_atlas_family'))
    )
    op.create_table('atlas_state',
    sa.Column('key', sa.String(length=40), nullable=False),
    sa.Column('value', JSON, nullable=False),
    sa.Column('at', WHEN, nullable=False),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_atlas_state'))
    )
    op.create_table('atlas_templates',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('builtin_key', sa.String(length=80), nullable=True),
    sa.Column('builtin_hash', sa.String(length=16), nullable=True),
    sa.Column('edited', sa.Boolean(), nullable=False),
    sa.Column('event_id', sa.String(length=80), nullable=False),
    sa.Column('category', sa.String(length=24), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('placeholders', JSON, nullable=False),
    sa.Column('traits', JSON, nullable=False),
    sa.Column('conditions', JSON, nullable=False),
    sa.Column('intensity', sa.Integer(), nullable=False),
    sa.Column('language', sa.String(length=8), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('model', sa.String(length=80), nullable=True),
    sa.Column('usage_count', sa.Integer(), nullable=False),
    sa.Column('last_used_at', WHEN, nullable=True),
    sa.Column('created_at', WHEN, server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', WHEN, server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_atlas_templates')),
    sa.UniqueConstraint('builtin_key', name=op.f('uq_atlas_templates_builtin_key'))
    )
    op.create_index(op.f('ix_atlas_templates_event_id'), 'atlas_templates', ['event_id'], unique=False)
    op.create_table('atlas_activity',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('at', WHEN, nullable=False),
    sa.Column('event_id', sa.String(length=80), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('alert_key', sa.String(length=160), nullable=True),
    sa.Column('template_id', sa.Uuid(), nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('original', sa.Text(), nullable=False),
    sa.Column('greeting', sa.Boolean(), nullable=False),
    sa.Column('spoken_at', WHEN, nullable=True),
    sa.ForeignKeyConstraint(['template_id'], ['atlas_templates.id'], name=op.f('fk_atlas_activity_template_id_atlas_templates'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_atlas_activity'))
    )
    op.create_index(op.f('ix_atlas_activity_alert_key'), 'atlas_activity', ['alert_key'], unique=False)
    op.create_index(op.f('ix_atlas_activity_at'), 'atlas_activity', ['at'], unique=False)
    op.create_index(op.f('ix_atlas_activity_event_id'), 'atlas_activity', ['event_id'], unique=False)
    # The built-in templates are not entered here: the module adds them, and adds or updates them after an update.
    family = sa.table('atlas_family', sa.column('id', sa.Uuid()), sa.column('name'), sa.column('spoken_name'), sa.column('pronunciation'),
                      sa.column('role'), sa.column('relationship'), sa.column('language'), sa.column('preferences', JSON),
                      sa.column('position', sa.Integer()))
    op.bulk_insert(family, [{'id': uuid.uuid4(), 'name': n, 'spoken_name': '', 'pronunciation': '', 'role': r, 'relationship': '',
                             'language': 'en', 'preferences': {'address_by_name': True}, 'position': i} for i, (n, r) in enumerate(FAMILY)])


def downgrade() -> None:
    for table in ('atlas_activity', 'atlas_templates', 'atlas_state', 'atlas_family', 'atlas_event_types', 'atlas_ai_requests'):
        op.drop_table(table)
    for column in ('wording_id', 'speech_text', 'original_message'):
        op.drop_column(DELIVERIES, column)
