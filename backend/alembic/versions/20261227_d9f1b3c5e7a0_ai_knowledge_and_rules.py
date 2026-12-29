"""ADR-230: AI knowledge base (documents, chunks) and insurance rules

Revision ID: d9f1b3c5e7a0
Revises: c7e9a1b3d5f8
Create Date: 2026-12-27 20:00:00.000000

- `ai_knowledge_sources`: an uploaded document (PDF, DOCX, TXT, MD), tenant-wide or of one
  project, with its extraction result and lifecycle (draft, approved, superseded, retired).
  A new version points at the one it replaces (`supersedes_id`). Project sources get the
  archive guard (ADR-140): an archived project's documents are read-only.
- `ai_knowledge_chunks`: the extracted text in pieces of about 1,200 characters, with page
  and heading, and a generated `tsvector` (GIN index) for full-text retrieval. The app role
  may insert and delete chunks but never change one.
- `insurance_rules`, `insurance_rule_versions`: versioned condition rules. Once a version
  leaves draft, a trigger refuses changes to what it says (only its end date may still be
  set, when a later version takes over). One open draft or submitted version per rule.
- Permissions: `ai.knowledge.view` and `ai.rules.view` (every role), `ai.knowledge.manage`
  and `ai.rules.manage` (roles holding requirement.manage), `ai.knowledge.approve` and
  `ai.rules.approve` (roles holding testcase.approve).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d9f1b3c5e7a0"
down_revision = "c7e9a1b3d5f8"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TENANT_TABLES = (
    "ai_knowledge_sources",
    "ai_knowledge_chunks",
    "insurance_rules",
    "insurance_rule_versions",
)
DOC_TYPES = (
    "brd",
    "policy_wording",
    "product_note",
    "rate_card",
    "regulation",
    "process",
    "other",
)
RULE_CATEGORIES = (
    "eligibility",
    "underwriting",
    "premium",
    "discount",
    "documentation",
    "claims",
    "other",
)
PERMISSIONS: tuple[tuple[str, str, str | None], ...] = (
    ("ai.knowledge.view", "See approved knowledge documents and search them", None),
    (
        "ai.knowledge.manage",
        "Upload knowledge documents, add new versions, retire documents",
        "requirement.manage",
    ),
    (
        "ai.knowledge.approve",
        "Approve knowledge documents so AI agents may use them",
        "testcase.approve",
    ),
    ("ai.rules.view", "See insurance rules and evaluate them", None),
    (
        "ai.rules.manage",
        "Create insurance rules, draft, test and submit rule versions",
        "requirement.manage",
    ),
    (
        "ai.rules.approve",
        "Approve, reject or retire insurance rule versions",
        "testcase.approve",
    ),
)
TSV = (
    "setweight(to_tsvector('english', coalesce(section, '')), 'A') || "
    "setweight(to_tsvector('english', text), 'B')"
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
        "ai_knowledge_sources",
        _uuid_pk(),
        _tenant(),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("doc_type", sa.String(30), nullable=False),
        sa.Column("version_label", sa.String(50), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column(
            "supersedes_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_knowledge_sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(120), nullable=False),
        sa.Column("storage_path", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(64), nullable=False),
        sa.Column("extraction_status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("extraction_error", sa.Text(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column(
            "unreadable_pages",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("char_count", sa.Integer(), server_default="0", nullable=False),
        _user("uploaded_by", False),
        _user("approved_by", True),
        _ts("approved_at"),
        _ts("retired_at"),
        _ts("created_at", False),
        _ts("updated_at", False),
        sa.CheckConstraint(_in("doc_type", DOC_TYPES), name="ck_ai_knowledge_sources_doc_type"),
        sa.CheckConstraint(
            _in("status", ("draft", "approved", "superseded", "retired")),
            name="ck_ai_knowledge_sources_status",
        ),
        sa.CheckConstraint(
            _in("extraction_status", ("pending", "processing", "extracted", "partial", "failed")),
            name="ck_ai_knowledge_sources_extraction_status",
        ),
        sa.CheckConstraint(
            "effective_to is null or effective_from is null or effective_to >= effective_from",
            name="ck_ai_knowledge_sources_dates",
        ),
    )
    op.create_index(
        "ix_ai_knowledge_sources_status", "ai_knowledge_sources", ["tenant_id", "status"]
    )
    # A source has at most one live successor (a draft or approved new version).
    op.create_index(
        "uq_ai_knowledge_sources_successor",
        "ai_knowledge_sources",
        ["supersedes_id"],
        unique=True,
        postgresql_where=sa.text("status in ('draft', 'approved')"),
    )

    op.create_table(
        "ai_knowledge_chunks",
        _uuid_pk(),
        _tenant(),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_knowledge_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("section", sa.String(300), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("source_id", "seq", name="uq_ai_knowledge_chunks_seq"),
    )
    op.execute(
        f"ALTER TABLE ai_knowledge_chunks ADD COLUMN tsv tsvector "
        f"GENERATED ALWAYS AS ({TSV}) STORED"
    )
    op.execute("CREATE INDEX ix_ai_knowledge_chunks_tsv ON ai_knowledge_chunks USING gin (tsv)")

    op.create_table(
        "insurance_rules",
        _uuid_pk(),
        _tenant(),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        _user("created_by", False),
        _ts("created_at", False),
        _ts("updated_at", False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_insurance_rules_key"),
        sa.CheckConstraint(_in("category", RULE_CATEGORIES), name="ck_insurance_rules_category"),
    )

    op.create_table(
        "insurance_rule_versions",
        _uuid_pk(),
        _tenant(),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("insurance_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("applicability", postgresql.JSONB(), nullable=True),
        sa.Column("requirement", postgresql.JSONB(), nullable=False),
        sa.Column("outcome_on_fail", sa.String(10), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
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
        sa.UniqueConstraint("rule_id", "version", name="uq_insurance_rule_versions_version"),
        sa.CheckConstraint(
            _in("status", ("draft", "pending_approval", "approved", "rejected", "retired")),
            name="ck_insurance_rule_versions_status",
        ),
        sa.CheckConstraint(
            _in("outcome_on_fail", ("fail", "refer", "warn")),
            name="ck_insurance_rule_versions_outcome",
        ),
        sa.CheckConstraint(
            "effective_to is null or effective_to >= effective_from",
            name="ck_insurance_rule_versions_dates",
        ),
    )
    op.create_index(
        "uq_insurance_rule_versions_open",
        "insurance_rule_versions",
        ["rule_id"],
        unique=True,
        postgresql_where=sa.text("status in ('draft', 'pending_approval')"),
    )
    op.create_index(
        "ix_insurance_rule_versions_approved",
        "insurance_rule_versions",
        ["tenant_id", "status", "effective_from"],
    )
    op.execute(
        """
create function insurance_rule_versions_frozen() returns trigger language plpgsql as $$
begin
    if old.status <> 'draft' and (
        new.rule_id, new.version, new.applicability, new.requirement, new.outcome_on_fail,
        new.message, new.effective_from, new.knowledge_source_id, new.source_page,
        new.change_note, new.created_by
    ) is distinct from (
        old.rule_id, old.version, old.applicability, old.requirement, old.outcome_on_fail,
        old.message, old.effective_from, old.knowledge_source_id, old.source_page,
        old.change_note, old.created_by
    ) then
        raise exception 'A submitted rule version cannot be changed; create a new version';
    end if;
    return new;
end $$"""
    )
    op.execute(
        "create trigger insurance_rule_versions_frozen before update on insurance_rule_versions "
        "for each row execute function insurance_rule_versions_frozen()"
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
    # A chunk is never edited: re-extraction deletes and re-inserts.
    op.execute(f"REVOKE UPDATE, TRUNCATE ON ai_knowledge_chunks FROM {APP_ROLE}")
    _guard_archived("ai_knowledge_sources")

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
    _unguard_archived("ai_knowledge_sources")
    for table in reversed(TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute("drop trigger if exists insurance_rule_versions_frozen on insurance_rule_versions")
    op.execute("drop function if exists insurance_rule_versions_frozen()")
    op.drop_table("insurance_rule_versions")
    op.drop_table("insurance_rules")
    op.drop_table("ai_knowledge_chunks")
    op.drop_table("ai_knowledge_sources")
