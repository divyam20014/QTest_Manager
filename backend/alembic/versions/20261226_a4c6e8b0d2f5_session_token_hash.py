"""5.4 (C10): sessions.token_hash, the SHA-256 of the cookie secret

Revision ID: a4c6e8b0d2f5
Revises: f3a9c5e1b7d4
Create Date: 2026-12-26 12:00:00.000000

Until now the cookie value was `sessions.id`. New sessions get a random secret in the cookie
and only its hash here. The column is nullable on purpose: rows issued before this release
have no hash and are still accepted by id until they expire (24 h at most), so the deploy does
not sign everyone out. A NULL never matches a lookup by hash, and a row that has a hash is no
longer reachable by its id.
"""

import sqlalchemy as sa

from alembic import op

revision = "a4c6e8b0d2f5"
down_revision = "f3a9c5e1b7d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("token_hash", sa.String(), nullable=True))
    # Several NULLs are allowed by a unique index; non-NULL hashes must be unique.
    op.create_index("uq_sessions_token_hash", "sessions", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_sessions_token_hash", table_name="sessions")
    op.drop_column("sessions", "token_hash")
