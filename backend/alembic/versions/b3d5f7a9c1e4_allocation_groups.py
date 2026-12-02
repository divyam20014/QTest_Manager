"""allocation groups: the same set of test cases given in full to several testers (ADR-173)

* `test_allocation_groups`: one group = one set of repository test cases given in full to each
  of several testers. Each tester has their own allocation (and test run) in the group.
* `test_allocations.group_id`: the group an allocation is one tester's share of (null for an
  ordinary allocation).

Additive only. The downgrade removes the group column and table (allocations stay).

Revision ID: b3d5f7a9c1e4
Revises: e1a3b5c7d9f2
Create Date: 2026-12-03 09:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "b3d5f7a9c1e4"
down_revision = "e1a3b5c7d9f2"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLE = "test_allocation_groups"


def _guard_archived(table: str) -> None:
    """ADR-140: the same read-only guard every table of project records has."""
    sets = {
        "insert": ("new table as new_rows", ("new_rows",)),
        "update": ("old table as old_rows new table as new_rows", ("old_rows", "new_rows")),
        "delete": ("old table as old_rows", ("old_rows",)),
    }
    for operation, (transition, changed) in sets.items():
        name = f"archived_guard_{table}_{operation}"
        checks = "".join(
            f"""
    if exists (select 1 from projects p where p.archived_at is not null
               and p.id in (select project_id from {rows})) then
        raise exception using errcode = 'QT001',
            message = 'This project is archived, so it is read-only';
    end if;"""
            for rows in changed
        )
        op.execute(
            f"""
create function {name}() returns trigger language plpgsql as $$
begin
    if not exists (select 1 from projects where archived_at is not null) then
        return null;
    end if;
    if current_setting('app.allow_archived_write', true) = 'on' then
        return null;
    end if;{checks}
    return null;
end $$"""
        )
        op.execute(
            f"create trigger {name} after {operation} on {table} "
            f"referencing {transition} for each statement execute function {name}()"
        )


def _unguard_archived(table: str) -> None:
    for operation in ("insert", "update", "delete"):
        name = f"archived_guard_{table}_{operation}"
        op.execute(f"drop trigger if exists {name} on {table}")
        op.execute(f"drop function if exists {name}()")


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
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("char_length(btrim(name)) >= 3", name="ck_allocation_groups_name"),
    )
    op.create_index("ix_test_allocation_groups_tenant_id", TABLE, ["tenant_id"])
    op.create_index("ix_test_allocation_groups_project", TABLE, ["project_id", "created_at"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {APP_ROLE}")
    _guard_archived(TABLE)

    op.add_column(
        "test_allocations", sa.Column("group_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_test_allocations_group", "test_allocations", TABLE, ["group_id"], ["id"]
    )
    op.create_index("ix_test_allocations_group", "test_allocations", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_test_allocations_group", table_name="test_allocations")
    op.drop_constraint("fk_test_allocations_group", "test_allocations", type_="foreignkey")
    op.drop_column("test_allocations", "group_id")
    _unguard_archived(TABLE)
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {TABLE}")
    op.drop_table(TABLE)
