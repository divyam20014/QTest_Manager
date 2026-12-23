"""Wave 2.5 (N12): user_pin_lists, favourites and recents stored per user

Revision ID: f3a9c5e1b7d4
Revises: e2a6c8d0f4b1
Create Date: 2026-12-23 10:00:00.000000
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "f3a9c5e1b7d4"
down_revision = "e2a6c8d0f4b1"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"


def upgrade() -> None:
    op.create_table(
        "user_pin_lists",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column(
            "items", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind in ('favourites','recents')", name="ck_user_pin_lists_kind"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "kind", name="uq_user_pin_lists_user_kind"),
    )
    op.create_index(
        op.f("ix_user_pin_lists_tenant_id"), "user_pin_lists", ["tenant_id"], unique=False
    )
    op.execute("ALTER TABLE user_pin_lists ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_pin_lists FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON user_pin_lists
        USING (tenant_id = current_setting('app.current_tenant', true)::uuid)
        WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::uuid)
        """
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON user_pin_lists TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON user_pin_lists")
    op.drop_table("user_pin_lists")
