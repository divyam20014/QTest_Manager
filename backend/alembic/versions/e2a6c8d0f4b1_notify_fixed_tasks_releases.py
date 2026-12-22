"""notifications for a fixed defect, a task given to someone and a signed release (1.11)

Widens two CHECK constraints on `notifications` and adds a nullable `project_id`.

* types: `defect_fixed`, `task_assigned`, `release_signed_off`
* entity types: `task`, `release`
* `project_id`: where the entity page is inside a project (tasks, releases); null for the rest

The downgrade deletes notifications of the new types, drops the column and restores both
constraints.

Revision ID: e2a6c8d0f4b1
Revises: d1f5b7c9e3a2
Create Date: 2026-12-23 09:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e2a6c8d0f4b1"
down_revision = "d1f5b7c9e3a2"
branch_labels = None
depends_on = None

_OLD_TYPES = (
    "'mention','test_case_assigned','defect_closed','review_requested','review_decided',"
    "'run_case_assigned','test_run_completed','defect_sla_breach',"
    "'defect_assigned','defect_reopened','defect_retest',"
    "'allocation_reminder','allocation_released'"
)
_NEW_TYPES = _OLD_TYPES + ",'defect_fixed','task_assigned','release_signed_off'"
_OLD_ENTITIES = "'test_case','defect','execution_step','test_run','repository_case'"
_NEW_ENTITIES = _OLD_ENTITIES + ",'task','release'"


def _set(types: str, entities: str) -> None:
    op.execute("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_type")
    op.execute(
        f"ALTER TABLE notifications ADD CONSTRAINT ck_notifications_type CHECK (type in ({types}))"
    )
    op.execute("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_entity_type")
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_entity_type "
        f"CHECK (entity_type in ({entities}))"
    )


def upgrade() -> None:
    op.add_column(
        "notifications",
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_notifications_project_id",
        "notifications",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    _set(_NEW_TYPES, _NEW_ENTITIES)


def downgrade() -> None:
    op.execute(
        "DELETE FROM notifications WHERE type in "
        "('defect_fixed','task_assigned','release_signed_off') "
        "OR entity_type in ('task','release')"
    )
    op.drop_constraint("fk_notifications_project_id", "notifications", type_="foreignkey")
    op.drop_column("notifications", "project_id")
    _set(_OLD_TYPES, _OLD_ENTITIES)
