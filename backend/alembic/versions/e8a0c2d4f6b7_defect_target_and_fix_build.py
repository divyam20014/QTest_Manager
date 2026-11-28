"""defects get a target release and a fixed-in build (ADR-156)

Revision ID: e8a0c2d4f6b7
Revises: d7f9b1c3e5a6
Create Date: 2026-11-28

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e8a0c2d4f6b7"
down_revision = "d7f9b1c3e5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The defect's own project must be the build's and the release's (composite keys).
    op.create_unique_constraint("uq_defects_id_project", "defects", ["id", "project_id"])
    for column, table, name in (
        ("target_release_id", "releases", "target_release"),
        ("fixed_in_build_id", "builds", "fixed_in_build"),
    ):
        op.add_column("defects", sa.Column(column, postgresql.UUID(as_uuid=True), nullable=True))
        op.create_foreign_key(
            f"fk_defects_{name}_same_project",
            "defects",
            table,
            [column, "project_id"],
            ["id", "project_id"],
        )
        op.create_index(f"ix_defects_{name}", "defects", [column])
    op.add_column(
        "tenants",
        sa.Column(
            "require_verify_before_close",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    # Target releases and fixed-in builds are lost.
    op.drop_column("tenants", "require_verify_before_close")
    for name, column in (
        ("fixed_in_build", "fixed_in_build_id"),
        ("target_release", "target_release_id"),
    ):
        op.drop_index(f"ix_defects_{name}", table_name="defects")
        op.drop_constraint(f"fk_defects_{name}_same_project", "defects", type_="foreignkey")
        op.drop_column("defects", column)
    op.drop_constraint("uq_defects_id_project", "defects", type_="unique")
