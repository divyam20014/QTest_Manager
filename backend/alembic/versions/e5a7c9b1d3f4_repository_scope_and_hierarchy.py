"""test case repository foundation: repository scope and domain hierarchy (ADR-162)

Adds the tenant-level test case repository next to the project-scoped test cases:

* `test_cases.scope` ('project' | 'repository'); `project_id` becomes nullable, and a
  CHECK ties the two together (project scope needs a project, repository scope has none).
  Every existing row is 'project', so existing behaviour is unchanged.
* `repo_domains`, `repo_products` (a product, or a sub-product through `parent_id`) and
  `repo_modules` (a module, or a submodule through `parent_id`): the repository's own
  hierarchy, tenant-level, under RLS. Project test modules are not touched.
* `test_cases.repo_product_id` / `test_cases.repo_module_id`: the position of a
  repository case in that hierarchy.

Additive only: nothing is dropped. The downgrade refuses while repository cases exist
(they cannot be given a project).

Revision ID: e5a7c9b1d3f4
Revises: b8d0f2a4c6e1
Create Date: 2026-11-30 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e5a7c9b1d3f4"
down_revision: Union[str, None] = "b8d0f2a4c6e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

APP_ROLE = "qtesthub_app"
TABLES = ("repo_domains", "repo_products", "repo_modules")


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table}
        USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
        """
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _common() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    # --- hierarchy -------------------------------------------------------------------
    op.create_table(
        "repo_domains",
        _uuid_pk(),
        *_common(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("char_length(btrim(name)) >= 1", name="ck_repo_domains_name"),
    )
    op.create_index("ix_repo_domains_tenant_id", "repo_domains", ["tenant_id"])
    # Live names are unique per tenant, case-insensitively; a deleted one frees its name.
    op.execute(
        "CREATE UNIQUE INDEX uq_repo_domains_name ON repo_domains (tenant_id, lower(name)) "
        "WHERE deleted_at IS NULL"
    )

    op.create_table(
        "repo_products",
        _uuid_pk(),
        sa.Column("domain_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        *_common(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["domain_id"], ["repo_domains.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["repo_products.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("char_length(btrim(name)) >= 1", name="ck_repo_products_name"),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id", name="ck_repo_products_not_self"
        ),
    )
    op.create_index("ix_repo_products_tenant_id", "repo_products", ["tenant_id"])
    op.create_index("ix_repo_products_domain_id", "repo_products", ["domain_id"])
    op.execute(
        "CREATE UNIQUE INDEX uq_repo_products_name ON repo_products "
        "(tenant_id, domain_id, COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), "
        "lower(name)) WHERE deleted_at IS NULL"
    )

    op.create_table(
        "repo_modules",
        _uuid_pk(),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        *_common(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["repo_products.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["repo_modules.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("char_length(btrim(name)) >= 1", name="ck_repo_modules_name"),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_repo_modules_not_self"),
    )
    op.create_index("ix_repo_modules_tenant_id", "repo_modules", ["tenant_id"])
    op.create_index("ix_repo_modules_product_id", "repo_modules", ["product_id"])
    op.execute(
        "CREATE UNIQUE INDEX uq_repo_modules_name ON repo_modules "
        "(tenant_id, product_id, COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), "
        "lower(name)) WHERE deleted_at IS NULL"
    )

    for table in TABLES:
        _rls(table)

    # --- test_cases ------------------------------------------------------------------
    op.add_column(
        "test_cases",
        sa.Column("scope", sa.String(), server_default="project", nullable=False),
    )
    op.add_column(
        "test_cases", sa.Column("repo_domain_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "test_cases", sa.Column("repo_product_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "test_cases", sa.Column("repo_module_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_test_cases_repo_domain_id", "test_cases", "repo_domains", ["repo_domain_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_test_cases_repo_product_id", "test_cases", "repo_products", ["repo_product_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_test_cases_repo_module_id", "test_cases", "repo_modules", ["repo_module_id"], ["id"]
    )
    op.alter_column("test_cases", "project_id", nullable=True)
    op.create_check_constraint(
        "ck_test_cases_scope",
        "test_cases",
        "(scope = 'project' AND project_id IS NOT NULL) "
        "OR (scope = 'repository' AND project_id IS NULL)",
    )
    # A project case never sits in the repository hierarchy.
    op.create_check_constraint(
        "ck_test_cases_repo_position",
        "test_cases",
        "scope = 'repository' OR (repo_domain_id IS NULL AND repo_product_id IS NULL "
        "AND repo_module_id IS NULL)",
    )
    op.create_index("ix_test_cases_tenant_scope", "test_cases", ["tenant_id", "scope"])
    op.create_index("ix_test_cases_repo_domain_id", "test_cases", ["repo_domain_id"])
    op.create_index("ix_test_cases_repo_product_id", "test_cases", ["repo_product_id"])
    op.create_index("ix_test_cases_repo_module_id", "test_cases", ["repo_module_id"])


def downgrade() -> None:
    conn = op.get_bind()
    count = conn.execute(
        sa.text("SELECT count(*) FROM test_cases WHERE scope = 'repository'")
    ).scalar_one()
    if count:
        raise RuntimeError(
            f"Cannot downgrade: {count} repository test case(s) exist and have no project. "
            "Delete them first."
        )
    op.drop_index("ix_test_cases_repo_module_id", table_name="test_cases")
    op.drop_index("ix_test_cases_repo_product_id", table_name="test_cases")
    op.drop_index("ix_test_cases_repo_domain_id", table_name="test_cases")
    op.drop_index("ix_test_cases_tenant_scope", table_name="test_cases")
    op.drop_constraint("ck_test_cases_repo_position", "test_cases", type_="check")
    op.drop_constraint("ck_test_cases_scope", "test_cases", type_="check")
    op.alter_column("test_cases", "project_id", nullable=False)
    op.drop_constraint("fk_test_cases_repo_module_id", "test_cases", type_="foreignkey")
    op.drop_constraint("fk_test_cases_repo_product_id", "test_cases", type_="foreignkey")
    op.drop_constraint("fk_test_cases_repo_domain_id", "test_cases", type_="foreignkey")
    op.drop_column("test_cases", "repo_module_id")
    op.drop_column("test_cases", "repo_product_id")
    op.drop_column("test_cases", "repo_domain_id")
    op.drop_column("test_cases", "scope")
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.drop_table(table)
