"""ADR-233: AI approvals and scheduled Copilot reports

Revision ID: c7e1f3a5b9d2
Revises: f3a5c7e9b1d4
Create Date: 2026-12-28 21:00:00.000000

- `ai_approvals`: a change an AI run suggested for an existing record (Phase 5: defect
  fields), bound to the target, the exact changes, the target's version and a hash of all
  of them. A trigger refuses changes to anything bound once written, and to the decision
  once taken: an approval is decided once and never reused. `fields` lists the changed
  field names, so the service can refuse a second pending approval for the same target
  and field. The app may not delete approvals. Project records, so the archive guard
  applies.
- `ai_report_schedules`: daily or weekly Copilot status reports for a project (optionally a
  release), with in-app recipients. Project records, so the archive guard applies.
- Notifications gain the type `ai_report_ready` and the entity type `ai_execution`.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c7e1f3a5b9d2"
down_revision = "f3a5c7e9b1d4"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLES = ("ai_approvals", "ai_report_schedules")

_OLD_TYPES = (
    "'mention','test_case_assigned','defect_closed','review_requested','review_decided',"
    "'run_case_assigned','test_run_completed','defect_sla_breach',"
    "'defect_assigned','defect_reopened','defect_retest',"
    "'allocation_reminder','allocation_released',"
    "'defect_fixed','task_assigned','release_signed_off'"
)
_NEW_TYPES = _OLD_TYPES + ",'ai_report_ready'"
_OLD_ENTITIES = (
    "'test_case','defect','execution_step','test_run','repository_case','task','release'"
)
_NEW_ENTITIES = _OLD_ENTITIES + ",'ai_execution'"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} in ({', '.join(repr(v) for v in values)})"


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
        primary_key=True,
    )


def _fk(name: str, target: str, nullable: bool, ondelete: str | None = None) -> sa.Column:
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
    )


def _ts(name: str, nullable: bool = True) -> sa.Column:
    if nullable:
        return sa.Column(name, sa.DateTime(timezone=True), nullable=True)
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _set_notification_checks(types: str, entities: str) -> None:
    op.execute("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_type")
    op.execute(
        f"ALTER TABLE notifications ADD CONSTRAINT ck_notifications_type CHECK (type in ({types}))"
    )
    op.execute("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_entity_type")
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_entity_type "
        f"CHECK (entity_type in ({entities}))"
    )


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
        "ai_approvals",
        _uuid_pk(),
        _fk("tenant_id", "tenants.id", False, "CASCADE"),
        _fk("project_id", "projects.id", False, "CASCADE"),
        _fk("execution_id", "ai_executions.id", True, "SET NULL"),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("target_type", sa.String(30), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_version", sa.Integer(), nullable=False),
        sa.Column("changes", postgresql.JSONB(), nullable=False),
        sa.Column("fields", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("params_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        _fk("requested_by", "users.id", False),
        _ts("created_at", False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _fk("decided_by", "users.id", True),
        _ts("decided_at"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            _in("status", ("pending", "applied", "rejected", "withdrawn", "expired", "stale")),
            name="ck_ai_approvals_status",
        ),
        sa.CheckConstraint(_in("action", ("defect.update_fields",)), name="ck_ai_approvals_action"),
    )
    op.create_index("ix_ai_approvals_target", "ai_approvals", ["target_type", "target_id"])
    op.create_index("ix_ai_approvals_status", "ai_approvals", ["tenant_id", "status"])
    op.create_index("ix_ai_approvals_project_id", "ai_approvals", ["project_id"])
    op.execute(
        """
create function ai_approvals_bound() returns trigger language plpgsql as $$
begin
    if (
        new.tenant_id, new.project_id, new.action, new.target_type, new.target_id,
        new.target_version, new.changes, new.fields, new.params_hash, new.requested_by,
        new.created_at, new.expires_at
    ) is distinct from (
        old.tenant_id, old.project_id, old.action, old.target_type, old.target_id,
        old.target_version, old.changes, old.fields, old.params_hash, old.requested_by,
        old.created_at, old.expires_at
    ) then
        raise exception 'An approval cannot be changed; propose a new one';
    end if;
    if old.status <> 'pending' and (new.status, new.decided_by, new.decided_at, new.note)
            is distinct from (old.status, old.decided_by, old.decided_at, old.note) then
        raise exception 'This approval has already been decided';
    end if;
    return new;
end $$"""
    )
    op.execute(
        "create trigger ai_approvals_bound before update on ai_approvals "
        "for each row execute function ai_approvals_bound()"
    )

    op.create_table(
        "ai_report_schedules",
        _uuid_pk(),
        _fk("tenant_id", "tenants.id", False, "CASCADE"),
        _fk("project_id", "projects.id", False, "CASCADE"),
        _fk("release_id", "releases.id", True, "CASCADE"),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("cadence", sa.String(10), nullable=False),
        sa.Column("recipient_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _fk("created_by", "users.id", False),
        _ts("created_at", False),
        _ts("updated_at", False),
        _ts("last_run_at"),
        _fk("last_execution_id", "ai_executions.id", True, "SET NULL"),
        sa.CheckConstraint(
            _in("cadence", ("daily", "weekly")), name="ck_ai_report_schedules_cadence"
        ),
        sa.CheckConstraint(
            "cardinality(recipient_ids) between 1 and 50", name="ck_ai_report_schedules_recipients"
        ),
    )
    op.create_index("ix_ai_report_schedules_project_id", "ai_report_schedules", ["project_id"])

    for table in TABLES:
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")
        _guard_archived(table)
    # Approvals are a decision record: never deleted by the app (the project cascade still
    # removes them with the project).
    op.execute(f"REVOKE DELETE ON ai_approvals FROM {APP_ROLE}")

    _set_notification_checks(_NEW_TYPES, _NEW_ENTITIES)


def downgrade() -> None:
    op.execute(
        "DELETE FROM notifications WHERE type = 'ai_report_ready' OR entity_type = 'ai_execution'"
    )
    _set_notification_checks(_OLD_TYPES, _OLD_ENTITIES)
    for table in reversed(TABLES):
        _unguard_archived(table)
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute("drop trigger if exists ai_approvals_bound on ai_approvals")
    op.execute("drop function if exists ai_approvals_bound()")
    op.drop_table("ai_report_schedules")
    op.drop_table("ai_approvals")
