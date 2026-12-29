"""allocations, work logs and weekly capacity (ADR-158)

Revision ID: a0c2e4f6b8d9
Revises: f9b1d3e5a7c8
Create Date: 2026-11-29

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "a0c2e4f6b8d9"
down_revision = "f9b1d3e5a7c8"
branch_labels = None
depends_on = None

_APP_ROLE = "qtesthub_app"
_CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
_PERMISSION = "worklog.record"


def _protect(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_CURRENT}) WITH CHECK (tenant_id = {_CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {_APP_ROLE}")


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
        op.execute(f"drop trigger {name} on {table}")
        op.execute(f"drop function {name}()")


def _uuid_column(name: str, *args, **kwargs) -> sa.Column:
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kwargs)


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "weekly_capacity_hours",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("40"),
        ),
    )
    op.create_check_constraint(
        "ck_tenants_weekly_capacity", "tenants", "weekly_capacity_hours between 1 and 168"
    )

    op.create_table(
        "resource_allocations",
        _uuid_column("id", primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _uuid_column("tenant_id", sa.ForeignKey("tenants.id"), nullable=False),
        _uuid_column("project_id", sa.ForeignKey("projects.id"), nullable=False),
        _uuid_column("user_id", sa.ForeignKey("users.id"), nullable=False),
        sa.Column("hours_per_week", sa.Numeric(5, 2), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        _uuid_column("created_by", sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "hours_per_week > 0 and hours_per_week <= 168", name="ck_allocation_hours"
        ),
        sa.CheckConstraint("start_date <= end_date", name="ck_allocation_dates"),
    )
    op.create_index("ix_allocations_project", "resource_allocations", ["project_id", "start_date"])
    op.create_index("ix_allocations_user", "resource_allocations", ["user_id", "start_date"])
    op.create_index("ix_allocations_tenant_id", "resource_allocations", ["tenant_id"])

    op.create_table(
        "work_logs",
        _uuid_column("id", primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _uuid_column("tenant_id", sa.ForeignKey("tenants.id"), nullable=False),
        _uuid_column("project_id", sa.ForeignKey("projects.id"), nullable=False),
        _uuid_column("task_id", nullable=False),
        _uuid_column("user_id", sa.ForeignKey("users.id"), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("hours", sa.Numeric(5, 2), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["task_id", "project_id"], ["tasks.id", "tasks.project_id"], name="fk_work_logs_task"
        ),
        sa.CheckConstraint("hours >= 0.25 and hours <= 24", name="ck_work_logs_hours"),
    )
    op.create_index("ix_work_logs_task", "work_logs", ["task_id"])
    op.create_index("ix_work_logs_user_date", "work_logs", ["user_id", "work_date"])
    op.create_index("ix_work_logs_project_date", "work_logs", ["project_id", "work_date"])
    op.create_index("ix_work_logs_tenant_id", "work_logs", ["tenant_id"])

    for table in ("resource_allocations", "work_logs"):
        _protect(table)
        _guard_archived(table)

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "insert into permissions (id, code, description) "
            "values (gen_random_uuid(), :code, 'Log time worked on a task')"
        ),
        {"code": _PERMISSION},
    )
    # Whoever can already work tasks can log time on them, built-in or custom role.
    bind.execute(
        sa.text(
            "insert into role_permissions (role_id, permission_id) "
            "select distinct g.role_id, w.id from role_permissions g "
            "join permissions held on held.id = g.permission_id "
            "and held.code in ('task.manage', 'task.transition') "
            "cross join permissions w where w.code = :code"
        ),
        {"code": _PERMISSION},
    )


def downgrade() -> None:
    # Allocations, work logs and the capacity setting are lost.
    bind = op.get_bind()
    for statement in (
        "delete from role_permissions where permission_id in "
        "(select id from permissions where code = :code)",
        "delete from permissions where code = :code",
    ):
        bind.execute(sa.text(statement), {"code": _PERMISSION})
    for table in ("work_logs", "resource_allocations"):
        _unguard_archived(table)
        op.drop_table(table)
    op.drop_constraint("ck_tenants_weekly_capacity", "tenants", type_="check")
    op.drop_column("tenants", "weekly_capacity_hours")
