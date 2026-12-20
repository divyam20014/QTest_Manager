"""background jobs can be scheduled for a retry

Adds ``background_jobs.run_after``: a job that failed with a transient error is put
back in the queue with this set to a later time (exponential backoff), and the
worker does not claim it before then. NULL means "run as soon as possible".

Revision ID: e2a4c6e8b0d3
Revises: d1f3a5c7e9b2
Create Date: 2026-12-19 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "e2a4c6e8b0d3"
down_revision = "d1f3a5c7e9b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "background_jobs", sa.Column("run_after", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("background_jobs", "run_after")
