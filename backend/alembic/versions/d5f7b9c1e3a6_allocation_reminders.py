"""reminders for allocated work, and release of work when a tester leaves (ADR-175)

* `test_allocation_reminders`: one row per run case and kind (`due_soon`, `overdue`) once the
  tester has been reminded, so the periodic sweep never reminds twice.
* Notification types `allocation_reminder` and `allocation_released`.

The downgrade removes the table and the two types (their notifications are deleted first).

Revision ID: d5f7b9c1e3a6
Revises: c4e6a8b0d2f5
Create Date: 2026-12-05 09:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d5f7b9c1e3a6"
down_revision = "c4e6a8b0d2f5"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLE = "test_allocation_reminders"

_OLD_TYPES = (
    "'mention','test_case_assigned','defect_closed','review_requested','review_decided',"
    "'run_case_assigned','test_run_completed','defect_sla_breach',"
    "'defect_assigned','defect_reopened','defect_retest'"
)
_NEW_TYPES = _OLD_TYPES + ",'allocation_reminder','allocation_released'"


def _set_notification_types(types: str) -> None:
    op.execute("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_type")
    op.execute(
        f"ALTER TABLE notifications ADD CONSTRAINT ck_notifications_type CHECK (type in ({types}))"
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["run_case_id"], ["test_run_cases.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_case_id", "kind", name="uq_allocation_reminders_case_kind"),
        sa.CheckConstraint("kind in ('due_soon','overdue')", name="ck_allocation_reminders_kind"),
    )
    op.create_index("ix_test_allocation_reminders_tenant_id", TABLE, ["tenant_id"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {APP_ROLE}")
    _set_notification_types(_NEW_TYPES)


def downgrade() -> None:
    op.execute(
        "DELETE FROM notifications WHERE type in ('allocation_reminder','allocation_released')"
    )
    _set_notification_types(_OLD_TYPES)
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {TABLE}")
    op.drop_table(TABLE)
