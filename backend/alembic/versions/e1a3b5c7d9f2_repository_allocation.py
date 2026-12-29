"""allocation of repository test cases and suites to projects and testers (ADR-168)

* `test_allocations`: one allocation = repository test cases (individually, or from suites,
  whole or in part) handed to a project, with a priority and start and due dates. It owns one
  test run in that project (`test_run_id`): execution stays in the existing runs and run cases.
* `test_allocation_items`: one row per repository test case in an allocation. It records the
  repository version that was allocated, the suite and suite version it came from, the project's
  own copy of the test case, and the run case.
* `test_allocation_assignments`: who was given an item, by whom and when, and when it ended
  (reassigned or cancelled). The run case holds the current tester; this keeps the history.
* `test_cases.source_repo_case_id` / `source_repo_version`: a project test case that is the
  project's copy of a repository test case, and the repository version it was copied from.

Additive only. The downgrade removes the allocations and the lineage columns.

Revision ID: e1a3b5c7d9f2
Revises: d0f2a4c6e8b1
Create Date: 2026-12-02 09:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e1a3b5c7d9f2"
down_revision = "d0f2a4c6e8b1"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLES = ("test_allocations", "test_allocation_items", "test_allocation_assignments")


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")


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


def _pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _now() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.add_column(
        "test_cases", sa.Column("source_repo_case_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column("test_cases", sa.Column("source_repo_version", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_test_cases_source_repo_case",
        "test_cases",
        "test_cases",
        ["source_repo_case_id"],
        ["id"],
    )
    op.create_check_constraint(
        "ck_test_cases_source_repo_scope",
        "test_cases",
        "source_repo_case_id IS NULL OR scope = 'project'",
    )
    # One live copy of a repository test case per project.
    op.execute(
        "CREATE UNIQUE INDEX uq_test_cases_project_copy ON test_cases "
        "(project_id, source_repo_case_id) "
        "WHERE source_repo_case_id IS NOT NULL AND deleted_at IS NULL"
    )

    op.create_table(
        "test_allocations",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("status", sa.String(), server_default="active", nullable=False),
        sa.Column("priority", sa.String(), server_default="Medium", nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("test_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        _now(),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["test_run_id"], ["test_runs.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["cancelled_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_run_id", name="uq_test_allocations_run"),
        sa.CheckConstraint("status in ('active','cancelled')", name="ck_test_allocations_status"),
        sa.CheckConstraint(
            "priority in ('Low','Medium','High','Critical')", name="ck_test_allocations_priority"
        ),
        sa.CheckConstraint("char_length(btrim(name)) >= 3", name="ck_test_allocations_name"),
        sa.CheckConstraint(
            "start_date IS NULL OR due_date IS NULL OR due_date >= start_date",
            name="ck_test_allocations_dates",
        ),
    )
    op.create_index("ix_test_allocations_tenant_id", "test_allocations", ["tenant_id"])
    op.create_index("ix_test_allocations_project", "test_allocations", ["project_id", "created_at"])

    op.create_table(
        "test_allocation_items",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("allocation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("repo_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("repo_case_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("repo_case_version", sa.Integer(), nullable=False),
        sa.Column("suite_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("suite_version", sa.Integer(), nullable=True),
        sa.Column("project_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        _now(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["allocation_id"], ["test_allocations.id"]),
        sa.ForeignKeyConstraint(["repo_case_id"], ["test_cases.id"]),
        sa.ForeignKeyConstraint(["repo_case_version_id"], ["test_case_versions.id"]),
        sa.ForeignKeyConstraint(["suite_id"], ["repo_suites.id"]),
        sa.ForeignKeyConstraint(["project_case_id"], ["test_cases.id"]),
        sa.ForeignKeyConstraint(["run_case_id"], ["test_run_cases.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("allocation_id", "repo_case_id", name="uq_allocation_items_case"),
        sa.UniqueConstraint("run_case_id", name="uq_allocation_items_run_case"),
    )
    op.create_index("ix_test_allocation_items_tenant_id", "test_allocation_items", ["tenant_id"])
    op.create_index("ix_test_allocation_items_alloc", "test_allocation_items", ["allocation_id"])
    op.create_index("ix_test_allocation_items_repo", "test_allocation_items", ["repo_case_id"])

    op.create_table(
        "test_allocation_assignments",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("allocation_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assignee_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assigned_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["allocation_item_id"], ["test_allocation_items.id"]),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["assigned_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "end_reason is null or end_reason in ('reassigned','cancelled','unassigned')",
            name="ck_allocation_assignments_end",
        ),
        sa.CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL)", name="ck_allocation_assignments_ended"
        ),
    )
    op.create_index(
        "ix_test_allocation_assignments_tenant_id", "test_allocation_assignments", ["tenant_id"]
    )
    # One current assignment per item.
    op.execute(
        "CREATE UNIQUE INDEX uq_allocation_assignments_current ON test_allocation_assignments "
        "(allocation_item_id) WHERE ended_at IS NULL"
    )
    op.create_index(
        "ix_allocation_assignments_assignee", "test_allocation_assignments", ["assignee_id"]
    )

    for table in TABLES:
        _rls(table)
    _guard_archived("test_allocations")


def downgrade() -> None:
    _unguard_archived("test_allocations")
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.drop_table(table)
    op.execute("DROP INDEX IF EXISTS uq_test_cases_project_copy")
    op.drop_constraint("ck_test_cases_source_repo_scope", "test_cases", type_="check")
    op.drop_constraint("fk_test_cases_source_repo_case", "test_cases", type_="foreignkey")
    op.drop_column("test_cases", "source_repo_version")
    op.drop_column("test_cases", "source_repo_case_id")
