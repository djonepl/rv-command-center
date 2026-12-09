"""checklist tables

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 18:30:35.458120
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('checklist_templates',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('draft', postgresql.JSONB(), nullable=False),
    sa.Column('draft_version', sa.Integer(), nullable=False),
    sa.Column('draft_dirty', sa.Boolean(), nullable=False),
    sa.Column('latest_version', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['updated_by'], ['core_users.id'], name=op.f('fk_checklist_templates_updated_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_templates'))
    )
    op.create_table('checklist_template_versions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('template_id', sa.Uuid(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('content', postgresql.JSONB(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('published_by', sa.Uuid(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['published_by'], ['core_users.id'], name=op.f('fk_checklist_template_versions_published_by_core_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['template_id'], ['checklist_templates.id'], name=op.f('fk_checklist_template_versions_template_id_checklist_templates')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_template_versions')),
    sa.UniqueConstraint('template_id', 'version', name=op.f('uq_checklist_template_versions_template_id'))
    )
    op.create_index(op.f('ix_checklist_template_versions_template_id'), 'checklist_template_versions', ['template_id'], unique=False)
    op.create_table('checklist_cycles',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('template_id', sa.Uuid(), nullable=False),
    sa.Column('template_version_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('current_stage', sa.Integer(), nullable=False),
    sa.Column('started_by', sa.Uuid(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_by', sa.Uuid(), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancel_reason', sa.Text(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('reservation_ref', sa.String(length=120), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['finished_by'], ['core_users.id'], name=op.f('fk_checklist_cycles_finished_by_core_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['started_by'], ['core_users.id'], name=op.f('fk_checklist_cycles_started_by_core_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['template_id'], ['checklist_templates.id'], name=op.f('fk_checklist_cycles_template_id_checklist_templates')),
    sa.ForeignKeyConstraint(['template_version_id'], ['checklist_template_versions.id'], name=op.f('fk_checklist_cycles_template_version_id_checklist_template_versions')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_cycles'))
    )
    op.create_index(op.f('ix_checklist_cycles_status'), 'checklist_cycles', ['status'], unique=False)
    op.create_index(op.f('ix_checklist_cycles_template_id'), 'checklist_cycles', ['template_id'], unique=False)
    op.create_index('uq_checklist_cycles_one_active', 'checklist_cycles', ['status'], unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table('checklist_stage_instances',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('cycle_id', sa.Uuid(), nullable=False),
    sa.Column('stage_def_id', sa.String(length=64), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('groups', postgresql.JSONB(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_by', sa.Uuid(), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['completed_by'], ['core_users.id'], name=op.f('fk_checklist_stage_instances_completed_by_core_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cycle_id'], ['checklist_cycles.id'], name=op.f('fk_checklist_stage_instances_cycle_id_checklist_cycles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_stage_instances'))
    )
    op.create_index(op.f('ix_checklist_stage_instances_cycle_id'), 'checklist_stage_instances', ['cycle_id'], unique=False)
    op.create_table('checklist_task_instances',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('cycle_id', sa.Uuid(), nullable=False),
    sa.Column('stage_id', sa.Uuid(), nullable=False),
    sa.Column('task_def_id', sa.String(length=64), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('instructions', sa.Text(), nullable=False),
    sa.Column('group', sa.String(length=60), nullable=True),
    sa.Column('required', sa.Boolean(), nullable=False),
    sa.Column('safety_critical', sa.Boolean(), nullable=False),
    sa.Column('completion_policy', sa.String(length=32), nullable=False),
    sa.Column('depends_on', postgresql.JSONB(), nullable=False),
    sa.Column('assign_role', sa.String(length=16), nullable=True),
    sa.Column('assign_user_id', sa.Uuid(), nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('state_by', sa.Uuid(), nullable=True),
    sa.Column('state_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['assign_user_id'], ['core_users.id'], name=op.f('fk_checklist_task_instances_assign_user_id_core_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cycle_id'], ['checklist_cycles.id'], name=op.f('fk_checklist_task_instances_cycle_id_checklist_cycles'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['stage_id'], ['checklist_stage_instances.id'], name=op.f('fk_checklist_task_instances_stage_id_checklist_stage_instances'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['state_by'], ['core_users.id'], name=op.f('fk_checklist_task_instances_state_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_task_instances'))
    )
    op.create_index(op.f('ix_checklist_task_instances_cycle_id'), 'checklist_task_instances', ['cycle_id'], unique=False)
    op.create_index(op.f('ix_checklist_task_instances_stage_id'), 'checklist_task_instances', ['stage_id'], unique=False)
    op.create_table('checklist_task_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('cycle_id', sa.Uuid(), nullable=False),
    sa.Column('task_id', sa.Uuid(), nullable=True),
    sa.Column('stage_id', sa.Uuid(), nullable=True),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('from_state', sa.String(length=16), nullable=True),
    sa.Column('to_state', sa.String(length=16), nullable=True),
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['core_users.id'], name=op.f('fk_checklist_task_events_actor_id_core_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cycle_id'], ['checklist_cycles.id'], name=op.f('fk_checklist_task_events_cycle_id_checklist_cycles'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['stage_id'], ['checklist_stage_instances.id'], name=op.f('fk_checklist_task_events_stage_id_checklist_stage_instances'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['task_id'], ['checklist_task_instances.id'], name=op.f('fk_checklist_task_events_task_id_checklist_task_instances'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_task_events'))
    )
    op.create_index(op.f('ix_checklist_task_events_cycle_id'), 'checklist_task_events', ['cycle_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_checklist_task_events_cycle_id'), table_name='checklist_task_events')
    op.drop_table('checklist_task_events')
    op.drop_index(op.f('ix_checklist_task_instances_stage_id'), table_name='checklist_task_instances')
    op.drop_index(op.f('ix_checklist_task_instances_cycle_id'), table_name='checklist_task_instances')
    op.drop_table('checklist_task_instances')
    op.drop_index(op.f('ix_checklist_stage_instances_cycle_id'), table_name='checklist_stage_instances')
    op.drop_table('checklist_stage_instances')
    op.drop_index('uq_checklist_cycles_one_active', table_name='checklist_cycles', postgresql_where=sa.text("status = 'active'"))
    op.drop_index(op.f('ix_checklist_cycles_template_id'), table_name='checklist_cycles')
    op.drop_index(op.f('ix_checklist_cycles_status'), table_name='checklist_cycles')
    op.drop_table('checklist_cycles')
    op.drop_index(op.f('ix_checklist_template_versions_template_id'), table_name='checklist_template_versions')
    op.drop_table('checklist_template_versions')
    op.drop_table('checklist_templates')
