"""Equipment: truck and rig, scale weighings, tickets, and documents in the service log

Revision ID: 0041
Revises: 0040
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

J = postgresql.JSONB()


def stamps() -> list[sa.Column]:
    return [sa.Column(n, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()) for n in ("created_at", "updated_at")]


def ref(name: str, target: str, ondelete: str = "SET NULL", nullable: bool = True, **kw) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable, **kw)


def upgrade() -> None:
    op.create_table(
        "rv_info_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        *stamps(),
    )
    op.create_table(
        "rv_info_profiles",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("data", J, nullable=False),
        sa.Column("sources", J, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        ref("photo_id", "rv_info_files.id"),
        ref("maintenance_id", "maint_vehicles.id"),
        *stamps(),
    )
    op.create_table(
        "rv_info_weighings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("weighed_on", sa.Date(), nullable=False, index=True),
        sa.Column("location", sa.String(160), nullable=False),
        *(sa.Column(n, sa.Integer(), nullable=True) for n in ("steer_lb", "drive_lb", "trailer_lb", "gross_lb", "truck_only_lb")),
        ref("compare_id", "rv_info_weighings.id"),
        sa.Column("same_load", sa.Boolean(), nullable=False),
        *(sa.Column(n, sa.Float(), nullable=True) for n in ("fresh_pct", "gray_pct", "black_pct", "fuel_pct")),
        sa.Column("notes", sa.Text(), nullable=False),
        ref("ticket_id", "rv_info_files.id"),
        ref("created_by", "core_users.id"),
        *stamps(),
    )
    op.create_table(
        "maint_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        ref("vehicle_id", "maint_vehicles.id", "CASCADE", False, index=True),
        ref("service_id", "maint_services.id", index=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        *stamps(),
    )


def downgrade() -> None:
    for t in ("maint_documents", "rv_info_weighings", "rv_info_profiles", "rv_info_files"):
        op.drop_table(t)
