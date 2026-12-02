"""an allocation is completed when its test run finishes (ADR-174)

* `test_allocations.status` may now be `completed` (besides `active` and `cancelled`).
* `test_allocations.completed_at`: when the run finished.
* Allocations whose run has already finished are marked completed.

The downgrade makes completed allocations active again and removes the column.

Revision ID: c4e6a8b0d2f5
Revises: b3d5f7a9c1e4
Create Date: 2026-12-04 09:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "c4e6a8b0d2f5"
down_revision = "b3d5f7a9c1e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "test_allocations", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint("ck_test_allocations_status", "test_allocations", type_="check")
    op.create_check_constraint(
        "ck_test_allocations_status",
        "test_allocations",
        "status in ('active','completed','cancelled')",
    )
    # Runs that finished before this change (an archived project's rows included).
    op.execute("SELECT set_config('app.allow_archived_write', 'on', true)")
    op.execute(
        "UPDATE test_allocations a SET status = 'completed', completed_at = r.finished_at "
        "FROM test_runs r WHERE r.id = a.test_run_id AND r.finished_at IS NOT NULL "
        "AND a.status = 'active'"
    )


def downgrade() -> None:
    op.execute("SELECT set_config('app.allow_archived_write', 'on', true)")
    op.execute("UPDATE test_allocations SET status = 'active' WHERE status = 'completed'")
    op.drop_constraint("ck_test_allocations_status", "test_allocations", type_="check")
    op.create_check_constraint(
        "ck_test_allocations_status", "test_allocations", "status in ('active','cancelled')"
    )
    op.drop_column("test_allocations", "completed_at")
