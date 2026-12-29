"""release checklist, sign-off with snapshot, and the release.signoff permission (ADR-157)

Revision ID: f9b1d3e5a7c8
Revises: e8a0c2d4f6b7
Create Date: 2026-11-29

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "f9b1d3e5a7c8"
down_revision = "e8a0c2d4f6b7"
branch_labels = None
depends_on = None

_APP_ROLE = "qtesthub_app"
_CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
_PERMISSION = "release.signoff"
# Never implied by editing: only these two system roles hold it to begin with.
_ROLES = ("admin", "qa_lead")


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


def _fk_release() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["release_id", "project_id"],
        ["releases.id", "releases.project_id"],
    )


def upgrade() -> None:
    op.create_table(
        "release_checklist_items",
        _uuid_column("id", primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _uuid_column("tenant_id", sa.ForeignKey("tenants.id"), nullable=False),
        _uuid_column("project_id", sa.ForeignKey("projects.id"), nullable=False),
        _uuid_column("release_id", nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        _uuid_column("done_by", sa.ForeignKey("users.id"), nullable=True),
        _uuid_column("created_by", sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        _fk_release(),
        sa.CheckConstraint("char_length(text) between 1 and 500", name="ck_release_checklist_text"),
    )
    op.create_index("ix_release_checklist_release", "release_checklist_items", ["release_id"])
    op.create_index("ix_release_checklist_tenant_id", "release_checklist_items", ["tenant_id"])

    op.create_table(
        "release_approvals",
        _uuid_column("id", primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _uuid_column("tenant_id", sa.ForeignKey("tenants.id"), nullable=False),
        _uuid_column("project_id", sa.ForeignKey("projects.id"), nullable=False),
        _uuid_column("release_id", nullable=False),
        _uuid_column("signed_by", sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "signed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("scope_hash", sa.String(64), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        _fk_release(),
    )
    op.create_index(
        "ix_release_approvals_release", "release_approvals", ["release_id", "signed_at"]
    )
    op.create_index("ix_release_approvals_tenant_id", "release_approvals", ["tenant_id"])
    # A sign-off is a record of what was signed: it is never changed or removed.
    op.execute(
        """
create function release_approvals_append_only() returns trigger language plpgsql as $$
begin
    raise exception using errcode = 'QT003',
        message = 'A release sign-off cannot be changed or deleted';
end $$"""
    )
    op.execute(
        "create trigger release_approvals_append_only before update or delete on release_approvals "
        "for each row execute function release_approvals_append_only()"
    )

    for table in ("release_checklist_items", "release_approvals"):
        _protect(table)
        _guard_archived(table)
    # Append-only for the application role too: no UPDATE or DELETE privilege.
    op.execute(f"REVOKE UPDATE, DELETE ON release_approvals FROM {_APP_ROLE}")

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "insert into permissions (id, code, description) "
            "values (gen_random_uuid(), :code, 'Sign off a release')"
        ),
        {"code": _PERMISSION},
    )
    bind.execute(
        sa.text(
            "insert into role_permissions (role_id, permission_id) "
            "select r.id, p.id from roles r cross join permissions p "
            "where r.tenant_id is null and r.code = any(:roles) and p.code = :code"
        ),
        {"roles": list(_ROLES), "code": _PERMISSION},
    )


def downgrade() -> None:
    # Checklists and sign-offs are lost.
    bind = op.get_bind()
    for statement in (
        "delete from role_permissions where permission_id in "
        "(select id from permissions where code = :code)",
        "delete from permissions where code = :code",
    ):
        bind.execute(sa.text(statement), {"code": _PERMISSION})
    op.execute("drop trigger release_approvals_append_only on release_approvals")
    op.execute("drop function release_approvals_append_only()")
    for table in ("release_approvals", "release_checklist_items"):
        _unguard_archived(table)
        op.drop_table(table)
