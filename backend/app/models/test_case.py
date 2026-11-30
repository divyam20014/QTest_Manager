import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class TestCase(Base, TenantScopedMixin):
    """Authoring-level document (ADR-001). Execution state lives on
    test_run_cases/execution_steps, never here."""

    __tablename__ = "test_cases"
    __table_args__ = (
        CheckConstraint("char_length(title) >= 5", name="ck_test_cases_title_len"),
        CheckConstraint(
            "(scope = 'project' AND project_id IS NOT NULL) "
            "OR (scope = 'repository' AND project_id IS NULL)",
            name="ck_test_cases_scope",
        ),
        CheckConstraint(
            "scope = 'repository' OR (repo_domain_id IS NULL AND repo_product_id IS NULL "
            "AND repo_module_id IS NULL)",
            name="ck_test_cases_repo_position",
        ),
        CheckConstraint(
            "status in ('draft','ready_for_review','approved','deprecated')",
            name="ck_test_cases_status",
        ),
        CheckConstraint(
            "priority in ('Low','Medium','High','Critical')", name="ck_test_cases_priority"
        ),
        CheckConstraint(
            "automation_status is null or automation_status in "
            "('Manual','Automated','Candidate for Automation')",
            name="ck_test_cases_automation_status",
        ),
    )

    # ADR-136: moves once per saved change; a save from an older copy is refused.
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # ADR-162: 'project' (a project's own case; project_id set) or 'repository' (a tenant
    # level repository case; project_id NULL). The database CHECK ck_test_cases_scope
    # ties the two, and models/soft_delete.py hides repository rows from every query
    # that does not ask for them with execution_options(include_repository=True).
    scope: Mapped[str] = mapped_column(
        String, nullable=False, default="project", server_default="project"
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=True
    )
    # Repository cases only: the position in the repository hierarchy (models/repository.py).
    # A domain is always set when the case is classified; product and module are optional
    # and, when set, belong to that domain (checked by the repository service).
    repo_domain_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_domains.id"), nullable=True
    )
    repo_product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_products.id"), nullable=True
    )
    repo_module_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_modules.id"), nullable=True
    )
    # ADR-168: a project case that is the project's copy of a repository case, and the
    # repository version it was copied from.
    source_repo_case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id"), nullable=True
    )
    source_repo_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Where a repository case was copied from (global library); the copy is independent.
    source_global_case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("global_test_cases.id"), nullable=True
    )
    source_global_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    priority: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="draft", server_default="draft"
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # ADR-097: manual flaky-test quarantine (never set automatically).
    quarantined: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    quarantine_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    quarantined_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    quarantined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Tier 3 (PV-7.3): optional module/folder grouping.
    module_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_modules.id"), nullable=True
    )
    # Tier 3: review-request/approval workflow. Narrows who may act on a
    # 'ready_for_review' case via approve/request_changes to this specific
    # user when set (falls back to anyone holding testcase.approve when
    # null, preserving today's behavior for callers that don't name a
    # reviewer).
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "test_case_versions.id", use_alter=True, name="fk_test_cases_current_version_id"
        ),
        nullable=True,
    )
    # ADR-115: human-readable id TC_000001, allocated per tenant from
    # entity_counters (app/services/display_id_service.py); immutable (DB trigger).
    display_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    display_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    test_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(Text, nullable=True)
    automation_status: Mapped[str | None] = mapped_column(
        Text, nullable=True, default="Manual", server_default="Manual"
    )
    environment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Free-text requirement / user-story id (the requirement link table stays
    # the source of truth for linked requirements).
    requirement_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ADR-165: archived repository cases are hidden from the default list and can be restored.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # ADR-115: soft delete (app/models/soft_delete.py hides rows with deleted_at set).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def own_project_id(self) -> uuid.UUID:
        """The project of a project test case. Project code reaches only project cases
        (models/soft_delete.py hides repository ones), so a missing project here is a bug."""
        if self.project_id is None:
            raise RuntimeError("repository test case has no project")
        return self.project_id


class TestCaseVersion(Base, TenantScopedMixin):
    """Immutable snapshot (ADR-003). Never updated once created."""

    __tablename__ = "test_case_versions"
    __table_args__ = (
        UniqueConstraint("test_case_id", "version_number", name="uq_test_case_versions_number"),
    )

    test_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    # Pass 2 (UI/UX + schema realignment): free-text spreadsheet-style
    # fields, versioned alongside title/description/steps per ADR-003's
    # immutable-snapshot model -- all optional, no workflow logic attached.
    scenario_id: Mapped[str | None] = mapped_column(String, nullable=True)
    scenario_description: Mapped[str | None] = mapped_column(String, nullable=True)
    prerequisite: Mapped[str | None] = mapped_column(String, nullable=True)
    test_data: Mapped[str | None] = mapped_column(String, nullable=True)
    # ADR-115: versioned content fields of the 22-field standard.
    postconditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TestCaseVersionStep(Base, TenantScopedMixin):
    """The join key used everywhere a step is referenced (ADR-002) — never a
    bare array index."""

    __tablename__ = "test_case_version_steps"
    __table_args__ = (
        UniqueConstraint("test_case_version_id", "step_number", name="uq_tcv_steps_number"),
        CheckConstraint("char_length(action) > 0", name="ck_tcv_steps_action_not_empty"),
        CheckConstraint("char_length(expected) > 0", name="ck_tcv_steps_expected_not_empty"),
    )

    test_case_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case_versions.id"), nullable=False
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    expected: Mapped[str] = mapped_column(String, nullable=False)
    test_data: Mapped[str | None] = mapped_column(Text, nullable=True)


class Attachment(Base, TenantScopedMixin):
    """Generic polymorphic file metadata; bytes live on disk (ADR-012)."""

    __tablename__ = "attachments"
    __table_args__ = (
        CheckConstraint(
            "owner_type in "
            "('test_case','test_case_version','defect','execution_step','requirement','task')",
            name="ck_attachments_owner_type",
        ),
    )

    owner_type: Mapped[str] = mapped_column(String, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    file_name: Mapped[str] = mapped_column(String, nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)
    storage_path: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String, nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
