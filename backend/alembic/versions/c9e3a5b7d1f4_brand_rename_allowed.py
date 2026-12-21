"""tenants.brand_rename_allowed: platform admin decides who may rename the application

Revision ID: c9e3a5b7d1f4
Revises: b8d2f4a6c0e3
Create Date: 2026-12-21 10:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "c9e3a5b7d1f4"
down_revision = "b8d2f4a6c0e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "brand_rename_allowed", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )


def downgrade() -> None:
    op.drop_column("tenants", "brand_rename_allowed")
