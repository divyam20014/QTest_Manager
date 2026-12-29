"""AI draft review (ADR-231): the Reviews tab's requests and responses."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

ReviewStatus = Literal["pending", "kept", "discarded"]


class DraftCounts(BaseModel):
    requirements: int = 0
    test_cases: int = 0
    pending: int = 0
    kept: int = 0
    discarded: int = 0


class DraftBatchOut(BaseModel):
    """One AI run that created drafts."""

    execution_id: UUID
    agent_key: str
    capability: str
    status: str
    project_id: UUID
    project_name: str | None
    source_title: str | None
    started_by_name: str | None
    created_at: datetime
    finished_at: datetime | None
    counts: DraftCounts


class DraftRecordOut(BaseModel):
    id: UUID
    entity_type: Literal["requirement", "test_case"]
    entity_id: UUID
    display_id: str | None
    title: str
    # The record's own status now (draft, in_review, approved...), or "deleted".
    record_status: str
    review_status: ReviewStatus
    source_ref: str | None
    citation: dict[str, Any] | None
    findings: list[dict[str, Any]] | None
    duplicates: list[dict[str, Any]] | None
    meta: dict[str, Any] | None
    scenario_type: str | None = None
    missing_for_review: list[str] = Field(default_factory=list)
    decided_by_name: str | None
    decided_at: datetime | None
    can_discard: bool
    children: list["DraftRecordOut"] = Field(default_factory=list)


class DraftBatchDetailOut(DraftBatchOut):
    warnings: list[str] = Field(default_factory=list)
    records: list[DraftRecordOut]


class DraftDecisionRequest(BaseModel):
    record_ids: list[UUID] = Field(min_length=1, max_length=200)
    decision: Literal["keep", "discard"]


class DraftSkipped(BaseModel):
    id: UUID
    reason: str


class DraftDecisionOut(BaseModel):
    decided: list[UUID]
    skipped: list[DraftSkipped]


class BrdWorkflowRequest(BaseModel):
    knowledge_source_id: UUID
    # Needed when the BRD is tenant-wide; must match it when the BRD belongs to a project.
    project_id: UUID | None = None
    generate_test_cases: bool = True
    cases_per_requirement: int = Field(default=2, ge=1, le=3)


class DomainQuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    project_id: UUID | None = None
