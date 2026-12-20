"""per-account login lockout and service-token expiry

Adds the counters behind the temporary lockout after repeated wrong passwords
(users.failed_login_count / users.locked_until) and an optional expiry for
service tokens (service_tokens.expires_at; NULL = no expiry, which is what
tokens issued before this migration keep).

Revision ID: d1f3a5c7e9b2
Revises: c0e2a4f6b8d1
Create Date: 2026-12-19 10:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "d1f3a5c7e9b2"
down_revision = "c0e2a4f6b8d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("failed_login_count", sa.SmallInteger(), nullable=False, server_default="0"),
    )
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "service_tokens", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("service_tokens", "expires_at")
    op.drop_column("users", "locked_until")
    op.drop_column("users", "failed_login_count")
