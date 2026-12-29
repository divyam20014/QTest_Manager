"""repository import and export: projectless import sessions, import and export history (ADR-166)

* `import_sessions.project_id` becomes nullable and the kind list gains 'repository_case'; a
  CHECK keeps the two together (a repository import has no project, every other kind has one).
* `repository_import_jobs`: one row per executed import (who, file, options, counts, a capped
  list of row errors for the error report, and the background job when it ran asynchronously).
* `repository_export_jobs`: one row per export (who, format, filters, row count, status and,
  for an asynchronous export, the stored file).

Additive. The downgrade removes repository import sessions and the two history tables.

Revision ID: c9e1f3a5b7d8
Revises: a7c9e1b3d5f6
Create Date: 2026-12-01 09:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c9e1f3a5b7d8"
down_revision = "a7c9e1b3d5f6"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLES = ("repository_import_jobs", "repository_export_jobs")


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
    op.alter_column("import_sessions", "project_id", nullable=True)
    op.drop_constraint("ck_import_sessions_kind", "import_sessions", type_="check")
    op.create_check_constraint(
        "ck_import_sessions_kind",
        "import_sessions",
        "kind in ('test_case','defect','requirement','repository_case')",
    )
    op.create_check_constraint(
        "ck_import_sessions_project",
        "import_sessions",
        "(kind = 'repository_case') = (project_id IS NULL)",
    )

    op.create_table(
        "repository_import_jobs",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(), nullable=True),
        sa.Column("file_type", sa.String(), nullable=True),
        sa.Column("status", sa.String(), server_default="running", nullable=False),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("update_existing", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("skip_duplicates", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("total_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "errors", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("background_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status in ('queued','running','succeeded','failed')",
            name="ck_repository_import_jobs_status",
        ),
        sa.CheckConstraint(
            "mode in ('all_or_nothing','skip_invalid')", name="ck_repository_import_jobs_mode"
        ),
    )
    op.create_index("ix_repository_import_jobs_tenant_id", "repository_import_jobs", ["tenant_id"])
    op.create_index(
        "ix_repository_import_jobs_created", "repository_import_jobs", ["tenant_id", "created_at"]
    )

    op.create_table(
        "repository_export_jobs",
        _pk(),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("format", sa.String(), nullable=False),
        sa.Column("scope", sa.String(), server_default="filtered", nullable=False),
        sa.Column(
            "filters", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("row_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(), server_default="running", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("filename", sa.String(), nullable=True),
        sa.Column("storage_ref", sa.String(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("background_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("format in ('xlsx','csv')", name="ck_repository_export_jobs_format"),
        sa.CheckConstraint(
            "scope in ('filtered','selected')", name="ck_repository_export_jobs_scope"
        ),
        sa.CheckConstraint(
            "status in ('queued','running','succeeded','failed')",
            name="ck_repository_export_jobs_status",
        ),
    )
    op.create_index("ix_repository_export_jobs_tenant_id", "repository_export_jobs", ["tenant_id"])
    op.create_index(
        "ix_repository_export_jobs_created", "repository_export_jobs", ["tenant_id", "created_at"]
    )

    for table in TABLES:
        _rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.drop_table(table)
    op.execute("DELETE FROM import_sessions WHERE kind = 'repository_case'")
    op.drop_constraint("ck_import_sessions_project", "import_sessions", type_="check")
    op.drop_constraint("ck_import_sessions_kind", "import_sessions", type_="check")
    op.create_check_constraint(
        "ck_import_sessions_kind", "import_sessions", "kind in ('test_case','defect','requirement')"
    )
    op.alter_column("import_sessions", "project_id", nullable=False)
