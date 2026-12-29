"""ADR-229: AI platform foundation - agent registry, tenant agent settings, executions

Revision ID: c7e9a1b3d5f8
Revises: b6d8f0a2c4e7
Create Date: 2026-12-27 18:00:00.000000

- `ai_agents`, `ai_agent_versions`: the product's agent definitions (synced from the TOML
  files in app/services/ai/agents). Global, like the permission list: no tenant column and
  no RLS. The app role may only SELECT and INSERT, so a version, once written, cannot be
  changed or removed by the application (the baseline default privileges would otherwise
  grant UPDATE and DELETE).
- `ai_tenant_agent_settings`: per organization, an agent switched off or pinned to an
  earlier version. Tenant-scoped with RLS.
- `ai_executions`, `ai_execution_steps`: every AI run and its steps. Tenant-scoped with RLS.
  A partial unique index stops the same user starting the same run twice while one is
  still queued or running.
- `ai_usage_logs.execution_id`: links metered model calls to their run.
- Permissions `ai.agent.run` (to every existing role, so nobody loses an AI feature they had:
  the assistant needed no permission before; each capability still checks its own
  permissions, so a Viewer can ask a question but not generate test cases) and
  `ai.agent.manage` (to every role holding tenant.settings.manage).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c7e9a1b3d5f8"
down_revision = "b6d8f0a2c4e7"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TENANT_TABLES = ("ai_tenant_agent_settings", "ai_executions", "ai_execution_steps")
STATUSES = (
    "created",
    "queued",
    "running",
    "waiting_for_input",
    "waiting_for_approval",
    "completed",
    "completed_with_warnings",
    "partially_completed",
    "failed",
    "cancelled",
    "expired",
)
PERMISSIONS: tuple[tuple[str, str, str | None], ...] = (
    ("ai.agent.run", "Run AI agents on records you can access", None),
    (
        "ai.agent.manage",
        "Switch AI agents on or off, pin versions and see every AI run",
        "tenant.settings.manage",
    ),
)


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
        primary_key=True,
    )


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    # --- global registry -------------------------------------------------------------
    op.create_table(
        "ai_agents",
        _uuid_pk(),
        sa.Column("key", sa.String(), nullable=False, unique=True),
        _created_at(),
    )
    op.create_table(
        "ai_agent_versions",
        _uuid_pk(),
        sa.Column(
            "agent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ai_agents.id"), nullable=False
        ),
        sa.Column("version", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("definition", postgresql.JSONB(), nullable=False),
        _created_at(),
        sa.UniqueConstraint("agent_id", "content_hash", name="uq_ai_agent_versions_hash"),
    )
    op.create_index("ix_ai_agent_versions_agent_id", "ai_agent_versions", ["agent_id"])
    for table in ("ai_agents", "ai_agent_versions"):
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")
        op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {APP_ROLE}")

    # --- per-tenant settings -----------------------------------------------------------
    op.create_table(
        "ai_tenant_agent_settings",
        _uuid_pk(),
        sa.Column(
            "tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False
        ),
        sa.Column(
            "agent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ai_agents.id"), nullable=False
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "pinned_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_agent_versions.id"),
            nullable=True,
        ),
        sa.Column(
            "updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("tenant_id", "agent_id", name="uq_ai_tenant_agent_settings"),
    )

    # --- executions ----------------------------------------------------------------------
    op.create_table(
        "ai_executions",
        _uuid_pk(),
        sa.Column(
            "tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False
        ),
        sa.Column(
            "agent_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_agent_versions.id"),
            nullable=False,
        ),
        sa.Column("agent_key", sa.String(), nullable=False),
        sa.Column("capability", sa.String(), nullable=False),
        sa.Column(
            "project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=True
        ),
        sa.Column("target_type", sa.String(), nullable=True),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "initiated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column(
            "parent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_executions.id"),
            nullable=True,
        ),
        sa.Column("status", sa.String(), nullable=False, server_default="created"),
        sa.Column("input", postgresql.JSONB(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("progress", sa.String(), nullable=True),
        sa.Column(
            "cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=True),
        _created_at(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in (" + ",".join(f"'{s}'" for s in STATUSES) + ")",
            name="ck_ai_executions_status",
        ),
    )
    op.create_index("ix_ai_executions_tenant_created", "ai_executions", ["tenant_id", "created_at"])
    op.create_index(
        "ix_ai_executions_initiator", "ai_executions", ["tenant_id", "initiated_by", "created_at"]
    )
    op.create_index(
        "uq_ai_executions_active_run",
        "ai_executions",
        ["tenant_id", "initiated_by", "capability", "input_hash"],
        unique=True,
        postgresql_where=sa.text("status in ('created','queued','running')"),
    )

    op.create_table(
        "ai_execution_steps",
        _uuid_pk(),
        sa.Column(
            "tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False
        ),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detail", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "kind in ('model_call','tool_call','validation','retrieval','rule')",
            name="ck_ai_execution_steps_kind",
        ),
        sa.CheckConstraint(
            "status in ('succeeded','failed','skipped')", name="ck_ai_execution_steps_status"
        ),
        sa.UniqueConstraint("execution_id", "seq", name="uq_ai_execution_steps_seq"),
    )

    for table in TENANT_TABLES:
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")

    # --- metering link ---------------------------------------------------------------------
    op.add_column(
        "ai_usage_logs",
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_executions.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # --- permissions -------------------------------------------------------------------------
    conn = op.get_bind()
    for code, description, granted_with in PERMISSIONS:
        permission_id = conn.execute(
            sa.text(
                "INSERT INTO permissions (code, description) VALUES (:code, :description) "
                "ON CONFLICT (code) DO UPDATE SET description = EXCLUDED.description "
                "RETURNING id"
            ),
            {"code": code, "description": description},
        ).scalar_one()
        if granted_with is None:
            conn.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT id, :permission_id FROM roles ON CONFLICT DO NOTHING"
                ),
                {"permission_id": permission_id},
            )
            continue
        conn.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission_id) "
                "SELECT rp.role_id, :permission_id FROM role_permissions rp "
                "JOIN permissions p ON p.id = rp.permission_id WHERE p.code = :granted_with "
                "ON CONFLICT DO NOTHING"
            ),
            {"permission_id": permission_id, "granted_with": granted_with},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for code, _, _ in PERMISSIONS:
        conn.execute(
            sa.text(
                "DELETE FROM role_permissions WHERE permission_id = "
                "(SELECT id FROM permissions WHERE code = :code)"
            ),
            {"code": code},
        )
        conn.execute(sa.text("DELETE FROM permissions WHERE code = :code"), {"code": code})
    op.drop_column("ai_usage_logs", "execution_id")
    for table in reversed(TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.drop_table("ai_execution_steps")
    op.drop_table("ai_executions")
    op.drop_table("ai_tenant_agent_settings")
    op.drop_table("ai_agent_versions")
    op.drop_table("ai_agents")
