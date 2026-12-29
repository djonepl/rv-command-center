"""atlas: conversations kept on request, and which user a family profile belongs to

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-29 16:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('atlas_chat_turns',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('conversation_id', sa.Uuid(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('question', sa.Text(), nullable=False),
    sa.Column('answer', sa.Text(), nullable=False),
    sa.Column('facts', postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), 'sqlite'), nullable=False),
    sa.Column('source', sa.String(length=8), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['core_users.id'], name=op.f('fk_atlas_chat_turns_user_id_core_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_atlas_chat_turns'))
    )
    op.create_index('ix_atlas_chat_turns_user_id_at', 'atlas_chat_turns', ['user_id', 'at'], unique=False)
    op.create_index(op.f('ix_atlas_chat_turns_at'), 'atlas_chat_turns', ['at'], unique=False)
    op.add_column('atlas_family', sa.Column('user_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f('fk_atlas_family_user_id_core_users'), 'atlas_family', 'core_users', ['user_id'], ['id'], ondelete='SET NULL')
    op.create_unique_constraint(op.f('uq_atlas_family_user_id'), 'atlas_family', ['user_id'])


def downgrade() -> None:
    op.drop_constraint(op.f('uq_atlas_family_user_id'), 'atlas_family', type_='unique')
    op.drop_constraint(op.f('fk_atlas_family_user_id_core_users'), 'atlas_family', type_='foreignkey')
    op.drop_column('atlas_family', 'user_id')
    op.drop_index(op.f('ix_atlas_chat_turns_at'), table_name='atlas_chat_turns')
    op.drop_index('ix_atlas_chat_turns_user_id_at', table_name='atlas_chat_turns')
    op.drop_table('atlas_chat_turns')
