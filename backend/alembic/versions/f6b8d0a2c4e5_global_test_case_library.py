"""platform-owned global test case library, plan entitlement, repository permissions (ADR-163)

* `global_test_cases`, `global_test_case_versions`, `global_test_case_version_steps`: the
  library maintained by Platform Admins. They have no `tenant_id`. Row-level security keys
  on the transaction setting `app.platform_admin` (set only by the platform routes):
  without it a session can read published content only and can write nothing, so a bug in
  tenant code cannot change the library. A database trigger makes published versions and
  their steps immutable for everybody.
* `plans.global_library_enabled`: the entitlement (default off; a Platform Admin turns it
  on per plan).
* `test_cases.source_global_case_id` / `source_global_version`: where a repository case was
  copied from (set by the copy action, later step).
* The tenant `repository.*` permissions and their grants to the system roles.

Additive only. The downgrade removes the library and the permissions (data is not kept).

Revision ID: f6b8d0a2c4e5
Revises: e5a7c9b1d3f4
Create Date: 2026-11-30 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f6b8d0a2c4e5"
down_revision = "e5a7c9b1d3f4"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
PLATFORM = "current_setting('app.platform_admin', true) = 'on'"

# code -> (description, system roles that hold it to begin with)
PERMISSIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "repository.view": (
        "View the test case repository",
        ("admin", "qa_lead", "manager", "tester"),
    ),
    "repository.create": ("Create repository test cases", ("admin", "qa_lead", "manager")),
    "repository.edit": ("Edit repository test cases", ("admin", "qa_lead", "manager")),
    "repository.publish": ("Publish repository test cases", ("admin", "qa_lead")),
    "repository.approve": ("Approve repository test cases", ("admin", "qa_lead")),
    "repository.import": ("Import repository test cases", ("admin", "qa_lead", "manager")),
    "repository.export": (
        "Export repository test cases",
        ("admin", "qa_lead", "manager"),
    ),
    "repository.global.view": (
        "Browse the global test case library",
        ("admin", "qa_lead", "manager", "tester"),
    ),
    "repository.global.copy": (
        "Copy global library test cases into the repository",
        ("admin", "qa_lead", "manager"),
    ),
    "repository.suite.manage": (
        "Manage reusable repository test suites",
        ("admin", "qa_lead", "manager"),
    ),
    "repository.audit.view": ("View the repository audit history", ("admin", "qa_lead")),
    "repository.settings.manage": ("Manage repository settings", ("admin",)),
}


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _policies(table: str, read_expr: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY global_read ON {table} FOR SELECT USING ({PLATFORM} OR ({read_expr}))"
    )
    op.execute(f"CREATE POLICY global_insert ON {table} FOR INSERT WITH CHECK ({PLATFORM})")
    op.execute(
        f"CREATE POLICY global_update ON {table} FOR UPDATE "
        f"USING ({PLATFORM}) WITH CHECK ({PLATFORM})"
    )
    op.execute(f"CREATE POLICY global_delete ON {table} FOR DELETE USING ({PLATFORM})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")


def upgrade() -> None:
    op.add_column(
        "plans",
        sa.Column("global_library_enabled", sa.Boolean(), server_default="false", nullable=False),
    )

    op.execute("CREATE SEQUENCE global_test_case_seq")
    op.execute(f"GRANT USAGE, SELECT ON SEQUENCE global_test_case_seq TO {APP_ROLE}")

    op.create_table(
        "global_test_cases",
        _uuid_pk(),
        sa.Column("display_seq", sa.Integer(), nullable=False),
        sa.Column("display_id", sa.String(), nullable=False),
        sa.Column("domain", sa.String(), nullable=False),
        sa.Column("product", sa.String(), nullable=True),
        sa.Column("sub_product", sa.String(), nullable=True),
        sa.Column("module", sa.String(), nullable=True),
        sa.Column("submodule", sa.String(), nullable=True),
        sa.Column("status", sa.String(), server_default="draft", nullable=False),
        sa.Column("current_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.ForeignKeyConstraint(["created_by"], ["platform_admins.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("display_id", name="uq_global_test_cases_display_id"),
        sa.CheckConstraint(
            "status in ('draft','published','retired')", name="ck_global_test_cases_status"
        ),
        sa.CheckConstraint("char_length(btrim(domain)) >= 1", name="ck_global_test_cases_domain"),
        sa.CheckConstraint(
            "(status = 'draft') = (current_version_id IS NULL)",
            name="ck_global_test_cases_published_has_version",
        ),
    )
    op.create_index("ix_global_test_cases_domain", "global_test_cases", ["domain"])
    op.create_index("ix_global_test_cases_status", "global_test_cases", ["status"])

    op.create_table(
        "global_test_case_versions",
        _uuid_pk(),
        sa.Column("global_test_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), server_default="draft", nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.String(), server_default="", nullable=False),
        sa.Column("priority", sa.String(), nullable=False),
        sa.Column("test_type", sa.Text(), nullable=True),
        sa.Column("severity", sa.Text(), nullable=True),
        sa.Column("automation_status", sa.Text(), server_default="Manual", nullable=True),
        sa.Column("environment", sa.Text(), nullable=True),
        sa.Column("requirement_ref", sa.Text(), nullable=True),
        sa.Column("scenario_id", sa.String(), nullable=True),
        sa.Column("scenario_description", sa.String(), nullable=True),
        sa.Column("prerequisite", sa.String(), nullable=True),
        sa.Column("test_data", sa.String(), nullable=True),
        sa.Column("postconditions", sa.Text(), nullable=True),
        sa.Column("expected_result", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("published_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["global_test_case_id"], ["global_test_cases.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["platform_admins.id"]),
        sa.ForeignKeyConstraint(["published_by"], ["platform_admins.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "global_test_case_id", "version_number", name="uq_global_test_case_versions_number"
        ),
        sa.CheckConstraint("status in ('draft','published')", name="ck_global_versions_status"),
        sa.CheckConstraint("char_length(title) >= 5", name="ck_global_versions_title_len"),
        sa.CheckConstraint(
            "priority in ('Low','Medium','High','Critical')", name="ck_global_versions_priority"
        ),
        sa.CheckConstraint(
            "automation_status is null or automation_status in "
            "('Manual','Automated','Candidate for Automation')",
            name="ck_global_versions_automation_status",
        ),
        sa.CheckConstraint(
            "(status = 'published') = (published_at IS NOT NULL)",
            name="ck_global_versions_published_at",
        ),
    )
    op.create_index(
        "ix_global_test_case_versions_case", "global_test_case_versions", ["global_test_case_id"]
    )
    # At most one draft per case.
    op.execute(
        "CREATE UNIQUE INDEX uq_global_versions_one_draft ON global_test_case_versions "
        "(global_test_case_id) WHERE status = 'draft'"
    )
    op.create_foreign_key(
        "fk_global_test_cases_current_version",
        "global_test_cases",
        "global_test_case_versions",
        ["current_version_id"],
        ["id"],
    )

    op.create_table(
        "global_test_case_version_steps",
        _uuid_pk(),
        sa.Column("global_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_number", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("expected", sa.String(), nullable=False),
        sa.Column("test_data", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["global_version_id"], ["global_test_case_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("global_version_id", "step_number", name="uq_global_steps_number"),
        sa.CheckConstraint("char_length(action) > 0", name="ck_global_steps_action"),
        sa.CheckConstraint("char_length(expected) > 0", name="ck_global_steps_expected"),
    )

    # --- row-level security: published is readable, writes need the platform setting ---
    _policies("global_test_cases", "status = 'published'")
    _policies(
        "global_test_case_versions",
        "status = 'published' AND EXISTS (SELECT 1 FROM global_test_cases c "
        "WHERE c.id = global_test_case_id AND c.status = 'published')",
    )
    _policies(
        "global_test_case_version_steps",
        "EXISTS (SELECT 1 FROM global_test_case_versions v WHERE v.id = global_version_id)",
    )

    # --- immutability of published content, for every role -------------------------------
    op.execute(
        """
        CREATE FUNCTION global_version_immutable() RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'published' THEN
                RAISE EXCEPTION 'published global test case versions are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER global_versions_immutable BEFORE UPDATE OR DELETE "
        "ON global_test_case_versions FOR EACH ROW EXECUTE FUNCTION global_version_immutable()"
    )
    op.execute(
        """
        CREATE FUNCTION global_steps_immutable() RETURNS trigger AS $$
        DECLARE v_status text;
        BEGIN
            SELECT status INTO v_status FROM global_test_case_versions
             WHERE id = CASE WHEN TG_OP = 'INSERT' THEN NEW.global_version_id
                             ELSE OLD.global_version_id END;
            IF v_status = 'published' THEN
                RAISE EXCEPTION 'steps of a published global test case version are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER global_steps_immutable BEFORE INSERT OR UPDATE OR DELETE "
        "ON global_test_case_version_steps FOR EACH ROW EXECUTE FUNCTION global_steps_immutable()"
    )

    # --- copy lineage on the tenant's test cases -----------------------------------------
    op.add_column(
        "test_cases",
        sa.Column("source_global_case_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("test_cases", sa.Column("source_global_version", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_test_cases_source_global_case",
        "test_cases",
        "global_test_cases",
        ["source_global_case_id"],
        ["id"],
    )
    op.create_index("ix_test_cases_source_global", "test_cases", ["source_global_case_id"])

    # --- permissions ---------------------------------------------------------------------
    bind = op.get_bind()
    for code, (description, roles) in PERMISSIONS.items():
        bind.execute(
            sa.text(
                "insert into permissions (id, code, description) "
                "values (gen_random_uuid(), :code, :description)"
            ),
            {"code": code, "description": description},
        )
        bind.execute(
            sa.text(
                "insert into role_permissions (role_id, permission_id) "
                "select r.id, p.id from roles r cross join permissions p "
                "where r.tenant_id is null and r.code = any(:roles) and p.code = :code"
            ),
            {"roles": list(roles), "code": code},
        )


def downgrade() -> None:
    bind = op.get_bind()
    codes = list(PERMISSIONS)
    bind.execute(
        sa.text(
            "delete from role_permissions where permission_id in "
            "(select id from permissions where code = any(:codes))"
        ),
        {"codes": codes},
    )
    bind.execute(sa.text("delete from permissions where code = any(:codes)"), {"codes": codes})

    op.drop_index("ix_test_cases_source_global", table_name="test_cases")
    op.drop_constraint("fk_test_cases_source_global_case", "test_cases", type_="foreignkey")
    op.drop_column("test_cases", "source_global_version")
    op.drop_column("test_cases", "source_global_case_id")

    # The triggers block deleting published rows; they go first.
    op.execute("DROP TRIGGER IF EXISTS global_steps_immutable ON global_test_case_version_steps")
    op.execute("DROP TRIGGER IF EXISTS global_versions_immutable ON global_test_case_versions")
    op.execute("DROP FUNCTION IF EXISTS global_steps_immutable()")
    op.execute("DROP FUNCTION IF EXISTS global_version_immutable()")
    op.drop_table("global_test_case_version_steps")
    op.drop_constraint(
        "fk_global_test_cases_current_version", "global_test_cases", type_="foreignkey"
    )
    op.drop_table("global_test_case_versions")
    op.drop_table("global_test_cases")
    op.execute("DROP SEQUENCE IF EXISTS global_test_case_seq")
    op.drop_column("plans", "global_library_enabled")
