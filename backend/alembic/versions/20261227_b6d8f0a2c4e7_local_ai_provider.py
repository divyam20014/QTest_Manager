"""ADR-228: Gemini retired; AI runs on the local model server

Revision ID: b6d8f0a2c4e7
Revises: a4c6e8b0d2f5
Create Date: 2026-12-27 12:00:00.000000

Drops `tenants.ai_api_key_encrypted` (the Gemini API key; the local model needs none) and
moves every tenant's `ai_provider` to "local", the only provider left, with a check
constraint so an unknown provider cannot be stored.

Approved by the owner on 2026-12-27 knowing that the stored, encrypted Gemini keys are
deleted. The downgrade restores the column empty and the provider as "gemini"; the keys
themselves cannot come back. `ai_enabled` is left as it was.
"""

import sqlalchemy as sa

from alembic import op

revision = "b6d8f0a2c4e7"
down_revision = "a4c6e8b0d2f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("tenants", "ai_api_key_encrypted")
    op.execute("UPDATE tenants SET ai_provider = 'local' WHERE ai_provider <> 'local'")
    op.alter_column("tenants", "ai_provider", server_default="local")
    op.create_check_constraint("ck_tenants_ai_provider", "tenants", "ai_provider in ('local')")


def downgrade() -> None:
    op.drop_constraint("ck_tenants_ai_provider", "tenants", type_="check")
    op.alter_column("tenants", "ai_provider", server_default="gemini")
    op.execute("UPDATE tenants SET ai_provider = 'gemini'")
    op.add_column("tenants", sa.Column("ai_api_key_encrypted", sa.String(), nullable=True))
