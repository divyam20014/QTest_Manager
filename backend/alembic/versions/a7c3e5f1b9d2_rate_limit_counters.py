"""shared counters for the sign-in rate limits

``rate_limit_counters`` holds one fixed-window counter per limited request key, so the
sign-in, MFA, signup and password endpoints are limited across every uvicorn worker and
replica instead of once per process. UNLOGGED: counters are throwaway state, and skipping
the write-ahead log keeps the per-request upsert cheap. No row-level security: the key
is a client address and route, never tenant data.

Revision ID: a7c3e5f1b9d2
Revises: e2a4c6e8b0d3
Create Date: 2026-12-19 15:00:00.000000

"""

from alembic import op

revision = "a7c3e5f1b9d2"
down_revision = "e2a4c6e8b0d3"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE UNLOGGED TABLE rate_limit_counters (
            key text PRIMARY KEY,
            count integer NOT NULL,
            expires_at timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_rate_limit_counters_expires ON rate_limit_counters (expires_at)")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON rate_limit_counters TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rate_limit_counters")
