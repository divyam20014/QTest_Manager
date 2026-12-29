"""ADR-233: approvals for AI-suggested changes, Copilot report schedules, the AI dashboard."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

ApprovalField = Literal["severity", "priority", "root_cause"]
ApprovalStatus = Literal["pending", "applied", "rejected", "withdrawn", "expired", "stale"]
Cadence = Literal["daily", "weekly"]


class ApprovalProposeRequest(BaseModel):
    execution_id: UUID
    fields: list[ApprovalField] = Field(min_length=1, max_length=3)
    # An editor applying their own proposal does it in the same call.
    apply_now: bool = False


class ApprovalDecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class ApprovalChange(BaseModel):
    field: ApprovalField
    old: str | None
    new: str


class ApprovalOut(BaseModel):
    id: UUID
    project_id: UUID
    project_name: str
    execution_id: UUID | None
    action: str
    target_type: str
    target_id: UUID
    target_title: str
    target_display_id: str | None
    target_version: int
    changes: list[ApprovalChange]
    status: ApprovalStatus
    requested_by: UUID
    requested_by_name: str
    created_at: datetime
    expires_at: datetime
    decided_by: UUID | None
    decided_by_name: str | None
    decided_at: datetime | None
    note: str | None
    can_decide: bool
    can_withdraw: bool


class ReportScheduleIn(BaseModel):
    project_id: UUID
    release_id: UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    cadence: Cadence
    recipient_ids: list[UUID] = Field(min_length=1, max_length=50)
    enabled: bool = True


class ReportScheduleUpdate(BaseModel):
    release_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    cadence: Cadence | None = None
    recipient_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=50)
    enabled: bool | None = None


class ReportRecipient(BaseModel):
    id: UUID
    name: str


class ReportScheduleOut(BaseModel):
    id: UUID
    project_id: UUID
    project_name: str
    release_id: UUID | None
    release_name: str | None
    name: str
    cadence: Cadence
    recipients: list[ReportRecipient]
    enabled: bool
    created_by: UUID
    created_by_name: str
    created_at: datetime
    last_run_at: datetime | None
    last_execution_id: UUID | None


class StatusReportRequest(BaseModel):
    project_id: UUID
    release_id: UUID | None = None


class AIDashboardOut(BaseModel):
    days: int
    scope: Literal["organization", "mine"]
    runs_by_status: dict[str, int]
    runs_by_agent: list[dict[str, Any]]
    median_seconds: float | None
    drafts_pending: int
    drafts_kept: int
    drafts_discarded: int
    keep_rate: float | None
    approvals_by_status: dict[str, int]
