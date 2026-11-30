from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.test_case import VersionCompareOut

ApprovalMode = Literal["none", "single", "multi"]
ApprovalStatus = Literal["pending", "approved", "rejected", "withdrawn"]
StepName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class WorkflowStepIn(BaseModel):
    name: StepName
    role_id: UUID


class WorkflowIn(BaseModel):
    """none: no review; single: one approval (optionally by a named role); multi: 2 to 5
    ordered steps, each decided by the members of its role."""

    mode: ApprovalMode
    steps: list[WorkflowStepIn] = Field(default_factory=list, max_length=5)


class WorkflowStepOut(BaseModel):
    order: int
    name: str
    role_id: UUID | None
    role_name: str | None


class ApproverRole(BaseModel):
    id: UUID
    name: str
    is_system: bool


class WorkflowOut(BaseModel):
    mode: ApprovalMode
    steps: list[WorkflowStepOut]
    updated_at: datetime | None


class DecisionOut(BaseModel):
    step_order: int
    step_name: str
    decision: Literal["approved", "rejected"]
    decided_by: UUID
    decided_by_name: str | None
    reason: str | None
    decided_at: datetime


class ApprovalOut(BaseModel):
    id: UUID
    test_case_id: UUID
    version_number: int
    status: ApprovalStatus
    submitted_by: UUID
    submitted_by_name: str | None
    submitted_at: datetime
    completed_at: datetime | None
    current_step: int
    total_steps: int
    # The step waiting for a decision (pending only).
    waiting_for: str | None
    steps: list[WorkflowStepOut]
    decisions: list[DecisionOut]
    # Whether the caller may decide it now (role of the step, and not their own submission).
    can_decide: bool = False


class InboxItem(BaseModel):
    approval: ApprovalOut
    test_case_id: UUID
    display_id: str | None
    title: str
    priority: str


class InboxResponse(BaseModel):
    items: list[InboxItem]
    total: int


class RejectRequest(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]


class DecisionRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = None


class FieldChange(BaseModel):
    field: str
    label: str
    old: str | None
    new: str | None


class RepoVersionCompare(VersionCompareOut):
    """The existing title, description and step diff, plus the other template fields."""

    field_changes: list[FieldChange]
