"""reusable repository test suites with version history, and the allocation permissions (ADR-167)

* `repo_suites`: a named, reusable collection of repository test cases (optionally grouped by
  a `collection` label), archived rather than deleted.
* `repo_suite_versions` and `repo_suite_version_cases`: every change to the membership or the
  order writes a new immutable version (the application role cannot update or delete them), so
  the history of what a suite contained, and when, is kept.
* The tenant permissions `allocation.view`, `allocation.create`, `allocation.assign` and
  `allocation.reassign` and their grants to the system roles.

Additive only. The downgrade removes the suites and the permissions.

Revision ID: d0f2a4c6e8b1
Revises: c9e1f3a5b7d8
Create Date: 2026-12-01 14:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d0f2a4c6e8b1"
down_revision = "c9e1f3a5b7d8"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLES = ("repo_suites", "repo_suite_versions", "repo_suite_version_cases")

PERMISSIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "allocation.view": (
        "View allocations of repository test cases to projects and testers",
        ("admin", "qa_lead", "manager"),
    ),
    "allocation.create": (
        "Allocate repository test cases and suites to a project",
        ("admin", "qa_lead", "manager"),
    ),
    "allocation.assign": (
        "Assign allocated test cases to testers",
        ("admin", "qa_lead", "manager"),
    ),
    "allocation.reassign": (
        "Move allocated test cases from one tester to another",
        ("admin", "qa_lead", "manager"),
    ),
}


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


def upgrade() -> None:
    op.create_table(
        "repo_suites",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("collection", sa.String(), nullable=True),
        sa.Column("current_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["archived_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("char_length(btrim(name)) >= 3", name="ck_repo_suites_name"),
        sa.CheckConstraint("current_version >= 1", name="ck_repo_suites_version"),
    )
    op.create_index("ix_repo_suites_tenant_id", "repo_suites", ["tenant_id"])
    op.execute(
        "CREATE UNIQUE INDEX uq_repo_suites_name ON repo_suites (tenant_id, lower(name)) "
        "WHERE archived_at IS NULL"
    )

    op.create_table(
        "repo_suite_versions",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("suite_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("case_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["suite_id"], ["repo_suites.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("suite_id", "version_number", name="uq_repo_suite_versions_number"),
    )
    op.create_index("ix_repo_suite_versions_tenant_id", "repo_suite_versions", ["tenant_id"])
    op.create_index("ix_repo_suite_versions_suite", "repo_suite_versions", ["suite_id"])

    op.create_table(
        "repo_suite_version_cases",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("suite_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("test_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["suite_version_id"], ["repo_suite_versions.id"]),
        sa.ForeignKeyConstraint(["test_case_id"], ["test_cases.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("suite_version_id", "test_case_id", name="uq_repo_suite_version_case"),
        sa.UniqueConstraint("suite_version_id", "position", name="uq_repo_suite_version_position"),
        sa.CheckConstraint("position >= 1", name="ck_repo_suite_version_position"),
    )
    op.create_index(
        "ix_repo_suite_version_cases_tenant_id", "repo_suite_version_cases", ["tenant_id"]
    )
    op.create_index(
        "ix_repo_suite_version_cases_case", "repo_suite_version_cases", ["test_case_id"]
    )

    for table in TABLES:
        _rls(table)
    # Versions are history: the application role can add them and nothing else.
    op.execute(f"REVOKE UPDATE, DELETE ON repo_suite_versions FROM {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON repo_suite_version_cases FROM {APP_ROLE}")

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
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.drop_table(table)
