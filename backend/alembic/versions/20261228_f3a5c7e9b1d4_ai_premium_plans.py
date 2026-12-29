"""ADR-232: premium plans and documents to validate

Revision ID: f3a5c7e9b1d4
Revises: e1a3c5b7d9f2
Create Date: 2026-12-28 18:00:00.000000

- `premium_plans`, `premium_plan_versions`: the premium engine's data. A plan (key, name,
  insurer, product) holds versions; a version holds the definition (rate tables, formula
  steps, rounding) as JSON, an optional applicability condition, effective dates and an
  optional citation. Versions follow the insurance rule lifecycle: once a version leaves
  draft, a trigger refuses changes to what it says (only its end date may still be set,
  when a later version takes over). One open draft or submitted version per plan.
  Tenant-wide, so no archive guard. Permissions are the existing ai.rules.* codes.
- Knowledge document types for documents to validate: quotation, proposal,
  policy_schedule, invoice, endorsement, cancellation.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "f3a5c7e9b1d4"
down_revision = "e1a3c5b7d9f2"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLES = ("premium_plans", "premium_plan_versions")
OLD_DOC_TYPES = (
    "brd",
    "policy_wording",
    "product_note",
    "rate_card",
    "regulation",
    "process",
    "other",
)
VALIDATION_DOC_TYPES = (
    "quotation",
    "proposal",
    "policy_schedule",
    "invoice",
    "endorsement",
    "cancellation",
)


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


def _tenant() -> sa.Column:
    return sa.Column(
        "tenant_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )


def _user(name: str, nullable: bool) -> sa.Column:
    return sa.Column(
        name, postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=nullable
    )


def _ts(name: str, nullable: bool = True) -> sa.Column:
    if nullable:
        return sa.Column(name, sa.DateTime(timezone=True), nullable=True)
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _doc_type_check(values: tuple[str, ...]) -> None:
    op.execute(
        "ALTER TABLE ai_knowledge_sources DROP CONSTRAINT IF EXISTS ck_ai_knowledge_sources_doc_type"
    )
    op.create_check_constraint(
        "ck_ai_knowledge_sources_doc_type", "ai_knowledge_sources", _in("doc_type", values)
    )


def upgrade() -> None:
    op.create_table(
        "premium_plans",
        _uuid_pk(),
        _tenant(),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("insurer", sa.String(120), nullable=True),
        sa.Column("product", sa.String(120), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        _user("created_by", False),
        _ts("created_at", False),
        _ts("updated_at", False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_premium_plans_key"),
    )
    op.create_table(
        "premium_plan_versions",
        _uuid_pk(),
        _tenant(),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("premium_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("applicability", postgresql.JSONB(), nullable=True),
        sa.Column("definition", postgresql.JSONB(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column(
            "knowledge_source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_knowledge_sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.Column("change_note", sa.Text(), nullable=True),
        _user("created_by", False),
        _ts("created_at", False),
        _ts("submitted_at"),
        _user("decided_by", True),
        _ts("decided_at"),
        sa.Column("decision_note", sa.Text(), nullable=True),
        _ts("retired_at"),
        sa.UniqueConstraint("plan_id", "version", name="uq_premium_plan_versions_version"),
        sa.CheckConstraint(
            _in("status", ("draft", "pending_approval", "approved", "rejected", "retired")),
            name="ck_premium_plan_versions_status",
        ),
        sa.CheckConstraint(
            "effective_to is null or effective_to >= effective_from",
            name="ck_premium_plan_versions_dates",
        ),
    )
    op.create_index(
        "uq_premium_plan_versions_open",
        "premium_plan_versions",
        ["plan_id"],
        unique=True,
        postgresql_where=sa.text("status in ('draft', 'pending_approval')"),
    )
    op.create_index(
        "ix_premium_plan_versions_approved",
        "premium_plan_versions",
        ["tenant_id", "status", "effective_from"],
    )
    op.create_index("ix_premium_plan_versions_plan_id", "premium_plan_versions", ["plan_id"])
    op.execute(
        """
create function premium_plan_versions_frozen() returns trigger language plpgsql as $$
begin
    if old.status <> 'draft' and (
        new.plan_id, new.version, new.applicability, new.definition, new.effective_from,
        new.knowledge_source_id, new.source_page, new.change_note, new.created_by
    ) is distinct from (
        old.plan_id, old.version, old.applicability, old.definition, old.effective_from,
        old.knowledge_source_id, old.source_page, old.change_note, old.created_by
    ) then
        raise exception 'A submitted premium plan version cannot be changed; create a new version';
    end if;
    return new;
end $$"""
    )
    op.execute(
        "create trigger premium_plan_versions_frozen before update on premium_plan_versions "
        "for each row execute function premium_plan_versions_frozen()"
    )
    for table in TABLES:
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")

    _doc_type_check(OLD_DOC_TYPES + VALIDATION_DOC_TYPES)


def downgrade() -> None:
    # Fails (check violation) while any document still uses a new type: retype or delete
    # those documents first.
    _doc_type_check(OLD_DOC_TYPES)
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute("drop trigger if exists premium_plan_versions_frozen on premium_plan_versions")
    op.execute("drop function if exists premium_plan_versions_frozen()")
    op.drop_table("premium_plan_versions")
    op.drop_table("premium_plans")
