"""Knowledge base and insurance rule schemas (ADR-230)."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

DocType = Literal[
    "brd",
    "policy_wording",
    "product_note",
    "rate_card",
    "regulation",
    "process",
    "other",
    # ADR-232: documents to validate (never approved, never searched)
    "quotation",
    "proposal",
    "policy_schedule",
    "invoice",
    "endorsement",
    "cancellation",
]
SourceStatus = Literal["draft", "approved", "superseded", "retired"]
ExtractionStatus = Literal["pending", "processing", "extracted", "partial", "failed"]
RuleCategory = Literal[
    "eligibility", "underwriting", "premium", "discount", "documentation", "claims", "other"
]
RuleVersionStatus = Literal["draft", "pending_approval", "approved", "rejected", "retired"]
OutcomeOnFail = Literal["fail", "refer", "warn"]
RuleResult = Literal[
    "pass", "fail", "refer", "warn", "not_applicable", "incomplete", "no_approved_version"
]


def _check_dates(start: date | None, end: date | None) -> None:
    if start and end and end < start:
        raise ValueError("effective_to must not be before effective_from")


# --- knowledge ---------------------------------------------------------------------------


class KnowledgeSourceUpdate(BaseModel):
    """Metadata of a draft source. Only the fields sent change."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    doc_type: DocType | None = None
    version_label: str | None = Field(default=None, max_length=50)
    effective_from: date | None = None
    effective_to: date | None = None


class KnowledgeSourceOut(BaseModel):
    id: UUID
    project_id: UUID | None
    project_name: str | None = None
    title: str
    doc_type: DocType
    version_label: str | None
    effective_from: date | None
    effective_to: date | None
    status: SourceStatus
    supersedes_id: UUID | None
    superseded_by_id: UUID | None = None
    file_name: str
    mime_type: str
    size_bytes: int
    extraction_status: ExtractionStatus
    extraction_error: str | None
    page_count: int | None
    unreadable_pages: list[int]
    chunk_count: int
    char_count: int
    uploaded_by: UUID
    uploaded_by_name: str | None = None
    approved_by: UUID | None
    approved_by_name: str | None = None
    approved_at: datetime | None
    retired_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # For the caller: may they approve it (permission, maker-checker, state)?
    can_approve: bool = False


class KnowledgeChunkOut(BaseModel):
    id: UUID
    seq: int
    page: int | None
    section: str | None
    text: str
    char_count: int


class KnowledgeSourceDetailOut(KnowledgeSourceOut):
    chunks: list[KnowledgeChunkOut]
    chunks_total: int


class Citation(BaseModel):
    source_id: UUID
    title: str
    version_label: str | None
    doc_type: DocType
    page: int | None
    section: str | None
    chunk_id: UUID


class KnowledgeHit(BaseModel):
    citation: Citation
    text: str
    rank: float


# --- rules -------------------------------------------------------------------------------


class RuleCreate(BaseModel):
    key: str = Field(min_length=2, max_length=80, pattern=r"^[a-z][a-z0-9_.-]*$")
    name: str = Field(min_length=1, max_length=200)
    category: RuleCategory
    description: str | None = Field(default=None, max_length=5000)


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    category: RuleCategory | None = None
    description: str | None = Field(default=None, max_length=5000)


class RuleVersionDraft(BaseModel):
    applicability: dict[str, Any] | None = None
    requirement: dict[str, Any]
    outcome_on_fail: OutcomeOnFail
    message: str = Field(min_length=1, max_length=2000)
    effective_from: date
    effective_to: date | None = None
    knowledge_source_id: UUID | None = None
    source_page: int | None = Field(default=None, ge=1)
    change_note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _dates(self) -> "RuleVersionDraft":
        _check_dates(self.effective_from, self.effective_to)
        return self


class RuleVersionOut(BaseModel):
    id: UUID
    rule_id: UUID
    version: int
    status: RuleVersionStatus
    applicability: dict[str, Any] | None
    requirement: dict[str, Any]
    applicability_text: str | None
    requirement_text: str
    facts: list[str]
    outcome_on_fail: OutcomeOnFail
    message: str
    effective_from: date
    effective_to: date | None
    knowledge_source_id: UUID | None
    knowledge_source_title: str | None = None
    source_page: int | None
    change_note: str | None
    created_by: UUID
    created_by_name: str | None = None
    created_at: datetime
    submitted_at: datetime | None
    decided_by: UUID | None
    decided_by_name: str | None = None
    decided_at: datetime | None
    decision_note: str | None
    retired_at: datetime | None
    can_decide: bool = False


class RuleOut(BaseModel):
    id: UUID
    key: str
    name: str
    category: RuleCategory
    description: str | None
    created_at: datetime
    updated_at: datetime
    # The version approved and in force today, if any, and the open (draft or submitted) one.
    current_version: int | None = None
    current_effective_to: date | None = None
    open_version: int | None = None
    open_status: RuleVersionStatus | None = None
    versions_count: int = 0


class RuleDetailOut(RuleOut):
    versions: list[RuleVersionOut]


class DecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ConditionCheckRequest(BaseModel):
    condition: Any


class ConditionCheckOut(BaseModel):
    valid: bool
    error: str | None = None
    path: str | None = None
    text: str | None = None
    facts: list[str] = []


class FactsRequest(BaseModel):
    facts: dict[str, Any] = Field(default_factory=dict)
    as_of: date | None = None


class EvaluateRequest(FactsRequest):
    rule_keys: list[str] | None = Field(default=None, max_length=200)
    category: RuleCategory | None = None


class RuleCitation(BaseModel):
    knowledge_source_id: UUID
    title: str | None
    page: int | None


class RuleResultOut(BaseModel):
    rule_key: str
    rule_name: str
    category: RuleCategory
    version: int | None
    result: RuleResult
    message: str | None
    missing_facts: list[str]
    invalid_facts: list[str]
    citation: RuleCitation | None = None
    trace: dict[str, Any] = {}


class EvaluateOut(BaseModel):
    as_of: date
    results: list[RuleResultOut]
    summary: dict[str, int]


class SuggestedFact(BaseModel):
    name: str
    type: str
    description: str
