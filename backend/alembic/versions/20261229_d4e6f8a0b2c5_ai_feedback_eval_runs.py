"""ADR-234: AI feedback, evaluation runs, and erasure of approval notes

Revision ID: d4e6f8a0b2c5
Revises: c7e1f3a5b9d2
Create Date: 2026-12-29 02:00:00.000000

- `ai_feedback`: one helpful / not helpful rating per person and AI run, with an optional
  reason and comment. The agent, version, capability and project are copied from the run so
  that analytics keeps its figures after the run is purged (`execution_id` becomes null).
  Not archive-guarded: a rating is about the AI, not a project record, and must stay
  erasable.
- `ai_eval_runs`: scores of the scripted evaluations (fixture files, no tenant data).
  Global like `ai_agents`: the app role may read and add rows, never change them.
- `ai_approvals_bound` also allows a decided approval's note to be cleared (and nothing
  else), so that erasing a user removes the free text they wrote.
- Index for the run purge and analytics on finished runs.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d4e6f8a0b2c5"
down_revision = "c7e1f3a5b9d2"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"

_BOUND_BODY = """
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
            is distinct from (old.status, old.decided_by, old.decided_at, old.note) then{erase}
        raise exception 'This approval has already been decided';
    end if;
    return new;
end"""

_ERASE = """
        if new.note is null and (new.status, new.decided_by, new.decided_at)
                is not distinct from (old.status, old.decided_by, old.decided_at) then
            return new;  -- erasure clears the note; nothing else may change
        end if;"""


def _bound(erase: bool) -> None:
    body = _BOUND_BODY.replace("{erase}", _ERASE if erase else "")
    op.execute(
        f"create or replace function ai_approvals_bound() returns trigger "
        f"language plpgsql as $${body} $$"
    )


def upgrade() -> None:
    op.create_table(
        "ai_feedback",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_executions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("agent_key", sa.String(60), nullable=False),
        sa.Column("agent_version", sa.String(40), nullable=True),
        sa.Column("capability", sa.String(60), nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("rating", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(20), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rating in ('helpful', 'not_helpful')", name="ck_ai_feedback_rating"),
        sa.CheckConstraint(
            "reason is null or (rating = 'not_helpful' and reason in "
            "('wrong', 'incomplete', 'made_up', 'too_slow', 'other'))",
            name="ck_ai_feedback_reason",
        ),
        sa.CheckConstraint(
            "comment is null or char_length(comment) <= 1000", name="ck_ai_feedback_comment"
        ),
        sa.UniqueConstraint("execution_id", "user_id", name="uq_ai_feedback_execution_user"),
    )
    op.create_index("ix_ai_feedback_tenant_created", "ai_feedback", ["tenant_id", "created_at"])
    op.create_index("ix_ai_feedback_user", "ai_feedback", ["tenant_id", "user_id"])
    op.execute("ALTER TABLE ai_feedback ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_feedback FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON ai_feedback "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ai_feedback TO {APP_ROLE}")

    op.create_table(
        "ai_eval_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column("suite", sa.String(30), nullable=False),
        sa.Column("agent_key", sa.String(60), nullable=False),
        sa.Column("agent_version", sa.String(40), nullable=True),
        sa.Column("capability", sa.String(60), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=True),
        sa.Column("cases", sa.Integer(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "run_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("suite in ('brd', 'insurance', 'copilot')", name="ck_ai_eval_runs_suite"),
        sa.CheckConstraint("cases >= 0", name="ck_ai_eval_runs_cases"),
    )
    op.create_index("ix_ai_eval_runs_capability", "ai_eval_runs", ["capability", "run_at"])
    op.execute(f"GRANT SELECT, INSERT ON ai_eval_runs TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON ai_eval_runs FROM {APP_ROLE}")

    op.create_index(
        "ix_ai_executions_tenant_finished", "ai_executions", ["tenant_id", "finished_at"]
    )
    _bound(erase=True)


def downgrade() -> None:
    _bound(erase=False)
    op.drop_index("ix_ai_executions_tenant_finished", table_name="ai_executions")
    op.drop_table("ai_eval_runs")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON ai_feedback")
    op.drop_table("ai_feedback")
