"""repository approval workflow, version-linked approvals, archive, immutable versions (ADR-165)

* `approval_workflows` (one row per tenant: mode none | single | multi) and
  `approval_workflow_steps` (ordered, each naming the role that decides it).
* `test_case_approvals`: one request per submission, tied to the exact
  `test_case_version_id` that was submitted, with a snapshot of the steps in force at that
  time; `test_case_approval_decisions`: one row per decision (who, step, approved or
  rejected, reason). Decisions are append-only for the application role.
* `test_cases.archived_at` / `archived_by`: archive and restore.
* Triggers: an approved version of a REPOSITORY test case, and its steps, can no longer
  change or be deleted (content columns only, so user erasure can still clear authorship).

Additive only; project test cases are untouched. The downgrade drops the new tables and
columns (approval history is lost).

Revision ID: a7c9e1b3d5f6
Revises: f6b8d0a2c4e5
Create Date: 2026-11-30 16:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a7c9e1b3d5f6"
down_revision = "f6b8d0a2c4e5"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLES = (
    "approval_workflows",
    "approval_workflow_steps",
    "test_case_approvals",
    "test_case_approval_decisions",
)


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")


def _pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _tenant() -> sa.Column:
    return sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False)


def upgrade() -> None:
    op.create_table(
        "approval_workflows",
        _pk(),
        _tenant(),
        sa.Column("mode", sa.String(), server_default="single", nullable=False),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", name="uq_approval_workflows_tenant"),
        sa.CheckConstraint("mode in ('none','single','multi')", name="ck_approval_workflows_mode"),
    )
    op.create_index("ix_approval_workflows_tenant_id", "approval_workflows", ["tenant_id"])

    op.create_table(
        "approval_workflow_steps",
        _pk(),
        _tenant(),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "step_order", name="uq_approval_steps_order"),
        sa.CheckConstraint("step_order >= 1", name="ck_approval_steps_order"),
        sa.CheckConstraint("char_length(btrim(name)) >= 1", name="ck_approval_steps_name"),
    )
    op.create_index(
        "ix_approval_workflow_steps_tenant_id", "approval_workflow_steps", ["tenant_id"]
    )

    op.create_table(
        "test_case_approvals",
        _pk(),
        _tenant(),
        sa.Column("test_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("test_case_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("submitted_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("status", sa.String(), server_default="pending", nullable=False),
        sa.Column("current_step", sa.Integer(), server_default="1", nullable=False),
        sa.Column("total_steps", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "steps", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["test_case_id"], ["test_cases.id"]),
        sa.ForeignKeyConstraint(["test_case_version_id"], ["test_case_versions.id"]),
        sa.ForeignKeyConstraint(["submitted_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status in ('pending','approved','rejected','withdrawn')",
            name="ck_test_case_approvals_status",
        ),
        sa.CheckConstraint("total_steps >= 1", name="ck_test_case_approvals_total"),
    )
    op.create_index("ix_test_case_approvals_tenant_id", "test_case_approvals", ["tenant_id"])
    op.create_index("ix_test_case_approvals_case", "test_case_approvals", ["test_case_id"])
    op.execute(
        "CREATE UNIQUE INDEX uq_test_case_approvals_one_pending ON test_case_approvals "
        "(test_case_id) WHERE status = 'pending'"
    )

    op.create_table(
        "test_case_approval_decisions",
        _pk(),
        _tenant(),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("step_name", sa.String(), nullable=False),
        sa.Column("decision", sa.String(), nullable=False),
        sa.Column("decided_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["approval_id"], ["test_case_approvals.id"]),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("approval_id", "step_order", name="uq_approval_decisions_step"),
        sa.CheckConstraint(
            "decision in ('approved','rejected')", name="ck_approval_decisions_decision"
        ),
        # A rejection always says why.
        sa.CheckConstraint(
            "decision = 'approved' OR char_length(btrim(coalesce(reason, ''))) >= 3",
            name="ck_approval_decisions_reason",
        ),
    )
    op.create_index(
        "ix_test_case_approval_decisions_tenant_id", "test_case_approval_decisions", ["tenant_id"]
    )

    for table in TABLES:
        _rls(table)
    # The decision trail is append-only for the application role.
    op.execute(f"REVOKE UPDATE, DELETE ON test_case_approval_decisions FROM {APP_ROLE}")

    op.add_column("test_cases", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "test_cases", sa.Column("archived_by", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_test_cases_archived_by", "test_cases", "users", ["archived_by"], ["id"]
    )

    # --- approved versions of repository cases are history ------------------------------
    op.execute(
        """
        CREATE FUNCTION repo_version_immutable() RETURNS trigger AS $$
        BEGIN
            IF OLD.approved_at IS NULL THEN
                IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM test_cases c
                           WHERE c.id = OLD.test_case_id AND c.scope = 'repository') THEN
                IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'an approved repository test case version cannot be deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF (NEW.test_case_id, NEW.version_number, NEW.title, NEW.description, NEW.scenario_id,
                NEW.scenario_description, NEW.prerequisite, NEW.test_data, NEW.postconditions,
                NEW.expected_result, NEW.approved_at)
               IS DISTINCT FROM
               (OLD.test_case_id, OLD.version_number, OLD.title, OLD.description, OLD.scenario_id,
                OLD.scenario_description, OLD.prerequisite, OLD.test_data, OLD.postconditions,
                OLD.expected_result, OLD.approved_at) THEN
                RAISE EXCEPTION 'an approved repository test case version is immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER repo_versions_immutable BEFORE UPDATE OR DELETE "
        "ON test_case_versions FOR EACH ROW EXECUTE FUNCTION repo_version_immutable()"
    )
    op.execute(
        """
        CREATE FUNCTION repo_version_steps_immutable() RETURNS trigger AS $$
        DECLARE v_id uuid;
        BEGIN
            v_id := CASE WHEN TG_OP = 'INSERT' THEN NEW.test_case_version_id
                         ELSE OLD.test_case_version_id END;
            IF EXISTS (SELECT 1 FROM test_case_versions v JOIN test_cases c ON c.id = v.test_case_id
                       WHERE v.id = v_id AND v.approved_at IS NOT NULL
                         AND c.scope = 'repository') THEN
                RAISE EXCEPTION 'steps of an approved repository test case version are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER repo_version_steps_immutable BEFORE INSERT OR UPDATE OR DELETE "
        "ON test_case_version_steps FOR EACH ROW EXECUTE FUNCTION repo_version_steps_immutable()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS repo_version_steps_immutable ON test_case_version_steps")
    op.execute("DROP TRIGGER IF EXISTS repo_versions_immutable ON test_case_versions")
    op.execute("DROP FUNCTION IF EXISTS repo_version_steps_immutable()")
    op.execute("DROP FUNCTION IF EXISTS repo_version_immutable()")
    op.drop_constraint("fk_test_cases_archived_by", "test_cases", type_="foreignkey")
    op.drop_column("test_cases", "archived_by")
    op.drop_column("test_cases", "archived_at")
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.drop_table(table)
