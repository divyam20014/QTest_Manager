"""user_invites.project_ids: the projects an invited person joins when they accept

Revision ID: d1f5b7c9e3a2
Revises: c9e3a5b7d1f4
Create Date: 2026-12-22 10:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d1f5b7c9e3a2"
down_revision = "c9e3a5b7d1f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_invites",
        sa.Column(
            "project_ids",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
    )


def downgrade() -> None:
    op.drop_column("user_invites", "project_ids")
