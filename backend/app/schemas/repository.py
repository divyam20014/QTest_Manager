"""ADR-164: the tenant test case repository. The case content is exactly the existing test
case template (the request classes extend the same `_TestCaseContent`), so sanitising, field
lengths and the 22-field standard stay one thing."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.schemas.repository_approval import ApprovalOut
from app.schemas.test_case import (
    MAX_STEPS,
    Priority,
    StepIn,
    StepOut,
    TestCaseStatus,
    Title,
    _TestCaseContent,
)

NodeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


# --- hierarchy ---------------------------------------------------------------------------


class DomainCreate(BaseModel):
    name: NodeName
    description: str | None = Field(default=None, max_length=1000)


class DomainUpdate(BaseModel):
    name: NodeName | None = None
    description: str | None = Field(default=None, max_length=1000)


class ProductCreate(BaseModel):
    domain_id: UUID
    # Set to make a sub-product of that product (it must be in the same domain).
    parent_id: UUID | None = None
    name: NodeName
    description: str | None = Field(default=None, max_length=1000)


class ProductUpdate(BaseModel):
    name: NodeName | None = None
    description: str | None = Field(default=None, max_length=1000)


class ModuleCreate(BaseModel):
    product_id: UUID
    # Set to make a submodule of that module (it must be in the same product).
    parent_id: UUID | None = None
    name: NodeName
    description: str | None = Field(default=None, max_length=1000)


class ModuleUpdate(BaseModel):
    name: NodeName | None = None
    description: str | None = Field(default=None, max_length=1000)


class DomainOut(BaseModel):
    id: UUID
    name: str
    description: str | None
    case_count: int


class ProductOut(BaseModel):
    id: UUID
    domain_id: UUID
    parent_id: UUID | None
    name: str
    description: str | None
    case_count: int


class ModuleOut(BaseModel):
    id: UUID
    product_id: UUID
    parent_id: UUID | None
    name: str
    description: str | None
    case_count: int


class HierarchyOut(BaseModel):
    domains: list[DomainOut]
    products: list[ProductOut]
    modules: list[ModuleOut]
    unclassified_count: int


# --- cases -------------------------------------------------------------------------------


class RepoPosition(BaseModel):
    """Where a case sits. A product belongs to the domain and a module to the product; the
    service refuses any other combination."""

    repo_domain_id: UUID | None = None
    repo_product_id: UUID | None = None
    repo_module_id: UUID | None = None


class RepoCaseCreate(_TestCaseContent, RepoPosition):
    """A new repository case (a draft). Only the title, priority and one step are required
    here, so work can be saved early; the template's other mandatory fields (module,
    preconditions, test data, expected result) are required to publish."""

    title: Title
    priority: Priority
    steps: list[StepIn] = Field(min_length=1, max_length=MAX_STEPS)
    description: str | None = Field(default="", max_length=20000)


class RepoCaseUpdate(_TestCaseContent, RepoPosition):
    """Only the fields sent change. Send a position field as null to clear it."""

    title: Title | None = None
    priority: Priority | None = None
    steps: list[StepIn] | None = Field(default=None, min_length=1, max_length=MAX_STEPS)
    # ADR-136: the `row_version` the caller read. Omit to skip the check.
    expected_version: int | None = None


class PathItem(BaseModel):
    id: UUID
    name: str


class RepoCaseSummary(BaseModel):
    id: UUID
    display_id: str | None
    title: str
    priority: str
    status: TestCaseStatus
    test_type: str | None
    severity: str | None
    automation_status: str | None
    domain: PathItem | None
    product: PathItem | None
    module: PathItem | None
    source_global_case_id: UUID | None
    source_global_version: int | None
    # The library's current published version of the source case; null for own cases and
    # when the library case is retired. Greater than source_global_version = newer exists.
    library_current_version: int | None = None
    version_number: int
    row_version: int
    created_at: datetime
    archived_at: datetime | None = None


class RepoCaseOut(RepoCaseSummary):
    description: str
    preconditions: str | None
    test_data: str | None
    expected_result: str | None
    postconditions: str | None
    scenario_id: str | None
    scenario_description: str | None
    environment: str | None
    requirement_ref: str | None
    steps: list[StepOut]
    # Where a copy came from, for display: the library's id of the case.
    source_global_display_id: str | None = None
    # The review in progress, or the latest finished one (a rejection reason stays visible).
    current_approval: ApprovalOut | None = None


class RepoCaseListResponse(BaseModel):
    items: list[RepoCaseSummary]
    total: int
    page: int
    page_size: int


BulkAction = Literal["update", "delete"]


class RepoBulkRequest(RepoPosition):
    """Many cases at once. `update` changes only the fields sent (priority and position,
    never the content); `delete` removes them from the repository (kept in the audit log)."""

    action: BulkAction
    test_case_ids: list[UUID] = Field(min_length=1, max_length=200)
    priority: Priority | None = None
    # Fields present in the request body (including explicit nulls) are applied.

    @model_validator(mode="after")
    def _needs_a_change(self) -> "RepoBulkRequest":
        if self.action == "update" and not self.model_fields_set - {"action", "test_case_ids"}:
            raise ValueError("send at least one field to change")
        return self


class RepoBulkItem(BaseModel):
    test_case_id: UUID
    ok: bool
    error: str | None = None


class RepoBulkResult(BaseModel):
    succeeded: int
    failed: int
    items: list[RepoBulkItem]
    # A scope is worked through in batches: how many matching cases this call left for the next.
    remaining: int = 0


class RepoReviewScope(BaseModel):
    """Everything in the repository (`all`), or in one domain, product or module with the
    products and modules under it."""

    level: Literal["all", "domain", "product", "module"]
    id: UUID | None = None

    @model_validator(mode="after")
    def _id_matches_level(self) -> "RepoReviewScope":
        if (self.level == "all") != (self.id is None):
            raise ValueError("send an id for a domain, product or module, and none for 'all'")
        return self


class RepoBulkReviewRequest(BaseModel):
    """Submit many drafts for review, or approve many cases that are waiting. Name the cases
    (`test_case_ids`) or a `scope`. Each case goes through the same checks as the single-case
    action; one that fails is reported, not fatal. With a scope, `approve` may also take the
    drafts in it (`include_drafts`): each is submitted and then approved."""

    action: Literal["submit", "approve"]
    test_case_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=200)
    scope: RepoReviewScope | None = None
    include_drafts: bool = False
    # Scope only: how many of the matching cases to pass over (those an earlier batch could not
    # move, which still match), so repeating the call works through a large scope.
    skip: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _ids_or_scope(self) -> "RepoBulkReviewRequest":
        if (self.test_case_ids is None) == (self.scope is None):
            raise ValueError("send either test_case_ids or a scope")
        if self.include_drafts and (self.scope is None or self.action != "approve"):
            raise ValueError("include_drafts applies to approving a scope")
        return self


class CopyFromGlobalRequest(BaseModel):
    global_case_ids: list[UUID] = Field(min_length=1, max_length=100)
    # Make another copy of a case that was copied before (default: skip it).
    copy_again: bool = False


class CopyItem(BaseModel):
    global_case_id: UUID
    # copied | already_copied | unavailable
    result: Literal["copied", "already_copied", "unavailable"]
    test_case_id: UUID | None = None
    display_id: str | None = None


class CopyFromGlobalResult(BaseModel):
    copied: int
    skipped: int
    items: list[CopyItem]


class RepoTrashItem(BaseModel):
    """ADR-186: a deleted repository test case that can still be restored."""

    id: UUID
    display_id: str | None
    title: str
    priority: str
    status: TestCaseStatus
    module: PathItem | None
    deleted_at: datetime
    deleted_by_name: str | None


class RepoTrashResponse(BaseModel):
    items: list[RepoTrashItem]
    total: int
    page: int
    page_size: int
