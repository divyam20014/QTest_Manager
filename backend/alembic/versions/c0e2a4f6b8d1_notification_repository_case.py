"""notifications can point at a repository test case

Review requests and decisions on repository test cases send notifications (ADR-177). A repository
case has no project, so the notification needs its own entity type to link to the Approvals tab.
The downgrade deletes those notifications first.

Revision ID: c0e2a4f6b8d1
Revises: b8d0f2a4c6e9
Create Date: 2026-12-06 14:00:00.000000

"""

from alembic import op

revision = "c0e2a4f6b8d1"
down_revision = "b8d0f2a4c6e9"
branch_labels = None
depends_on = None


def _set_entity_types(types: str) -> None:
    op.execute("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_entity_type")
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_entity_type "
        f"CHECK (entity_type in ({types}))"
    )


def upgrade() -> None:
    _set_entity_types("'test_case','defect','execution_step','test_run','repository_case'")


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE entity_type = 'repository_case'")
    _set_entity_types("'test_case','defect','execution_step','test_run'")
