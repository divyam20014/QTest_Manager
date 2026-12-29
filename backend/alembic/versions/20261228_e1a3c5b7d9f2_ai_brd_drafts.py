"""ADR-231: AI draft review records, workflow turns and the Scenario type field

Revision ID: e1a3c5b7d9f2
Revises: d9f1b3c5e7a0
Create Date: 2026-12-28 10:00:00.000000

- `ai_draft_records`: one row per requirement or test case an AI run created as a draft,
  with what a reviewer needs (citation to the BRD page, BRD reference, domain findings,
  possible duplicates) and the review decision (pending, kept, discarded). A test case
  record points at its requirement's record (`parent_id`). Rows go with their run when the
  run is purged (retention) and with their project. Archive guard (ADR-140).
- `ai_executions.status_changed_at`: when the run last entered the queue or started a turn.
  A long workflow runs in turns and goes back to the queue between them, so the sweeps
  measure from this time, not from when the run was created or first started.
- The "Scenario type" test case custom field (plan decision D): select, Positive, Negative,
  Edge, seeded for every existing tenant (new tenants get it at creation).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e1a3c5b7d9f2"
down_revision = "d9f1b3c5e7a0"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLE = "ai_draft_records"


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
    op.add_column(
        "ai_executions",
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        TABLE,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(20), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "parent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{TABLE}.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("source_ref", sa.String(100), nullable=True),
        sa.Column("citation", postgresql.JSONB(), nullable=True),
        sa.Column("findings", postgresql.JSONB(), nullable=True),
        sa.Column("duplicates", postgresql.JSONB(), nullable=True),
        sa.Column("meta", postgresql.JSONB(), nullable=True),
        sa.Column(
            "decided_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "entity_type in ('requirement','test_case')", name="ck_ai_draft_records_entity_type"
        ),
        sa.CheckConstraint(
            "status in ('pending','kept','discarded')", name="ck_ai_draft_records_status"
        ),
        sa.UniqueConstraint("entity_type", "entity_id", name="uq_ai_draft_records_entity"),
    )
    op.create_index("ix_ai_draft_records_tenant_id", TABLE, ["tenant_id"])
    op.create_index("ix_ai_draft_records_execution", TABLE, ["execution_id"])
    op.create_index("ix_ai_draft_records_project_status", TABLE, ["project_id", "status"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {APP_ROLE}")
    _guard_archived(TABLE)

    op.execute(
        """
        INSERT INTO custom_field_definitions
            (tenant_id, entity_type, field_key, label, field_type, options, required, sort_order)
        SELECT t.id, 'test_case', 'scenario_type', 'Scenario type', 'select',
               '["Positive", "Negative", "Edge"]'::json, false,
               coalesce((SELECT max(d.sort_order) + 1 FROM custom_field_definitions d
                         WHERE d.tenant_id = t.id AND d.entity_type = 'test_case'), 0)
        FROM tenants t
        ON CONFLICT (tenant_id, entity_type, field_key) DO NOTHING
        """
    )


def downgrade() -> None:
    # Removes the seeded field and any values set on it.
    op.execute(
        """
        DELETE FROM custom_field_values v USING custom_field_definitions d
        WHERE v.field_definition_id = d.id
          AND d.entity_type = 'test_case' AND d.field_key = 'scenario_type'
        """
    )
    op.execute(
        "DELETE FROM custom_field_definitions "
        "WHERE entity_type = 'test_case' AND field_key = 'scenario_type'"
    )
    _unguard_archived(TABLE)
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {TABLE}")
    op.drop_table(TABLE)
    op.drop_column("ai_executions", "status_changed_at")
