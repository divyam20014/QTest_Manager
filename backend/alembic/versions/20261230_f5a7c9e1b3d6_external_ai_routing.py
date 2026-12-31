"""external AI models: the organization switch and the shared provider allowance (ADR-236)

`tenants.ai_external_allowed` is off for every existing and new organization: nothing is sent
to an outside model until an admin switches it on.

`ai_provider_state` holds one row per external provider and model: today's request and usage
counts, a pause, and the last error. The allowance belongs to the server's API key, so the row
is shared by all organizations; it holds no tenant data and has no row-level security.

Revision ID: f5a7c9e1b3d6
Revises: d4e6f8a0b2c5
Create Date: 2026-12-30 20:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "f5a7c9e1b3d6"
down_revision = "d4e6f8a0b2c5"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "ai_external_allowed", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.execute(
        """
        CREATE TABLE ai_provider_state (
            provider text NOT NULL,
            model text NOT NULL,
            day date NOT NULL DEFAULT (now() AT TIME ZONE 'utc')::date,
            requests integer NOT NULL DEFAULT 0,
            units bigint NOT NULL DEFAULT 0,
            paused_until timestamptz,
            last_error text,
            last_error_at timestamptz,
            last_success_at timestamptz,
            PRIMARY KEY (provider, model)
        )
        """
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON ai_provider_state TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_provider_state")
    op.drop_column("tenants", "ai_external_allowed")
