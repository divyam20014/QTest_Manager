"""Phase 6: release scope, readiness, checklist and sign-off."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ScopeKind = Literal["tasks", "requirements", "runs", "plans", "defects", "cases"]


class ScopeCounts(BaseModel):
    tasks: int
    requirements: int
    runs: int
    plans: int
    defects: int
    cases: int


class CaseResults(BaseModel):
    """Each test case in the release's runs counted once, by its latest result."""

    passed: int
    failed: int
    blocked: int
    not_run: int
    not_applicable: int


class DefectFigures(BaseModel):
    open_by_severity: dict[str, int]
    open_total: int
    open_critical: int
    # Not counted as open, but not finished either: fixed and waiting for a retest, and parked.
    awaiting_verification: int = 0
    deferred: int = 0


class ChecklistItemOut(BaseModel):
    id: UUID
    position: int
    text: str
    done: bool
    done_at: datetime | None
    done_by: UUID | None
    done_by_name: str | None


class ReadinessFigures(BaseModel):
    scope: ScopeCounts
    tasks_done: int
    requirements_covered: int
    cases: CaseResults
    defects: DefectFigures


class SignOffOut(BaseModel):
    id: UUID
    signed_by: UUID
    signed_by_name: str | None
    signed_at: datetime
    note: str | None
    override_reason: str | None
    snapshot: dict
    # Compared with the release as it is now (the newest sign-off only).
    scope_changed_since: bool | None = None


class ReleaseReadinessOut(BaseModel):
    release_id: UUID
    release_name: str
    project_id: UUID
    status: str | None
    figures: ReadinessFigures
    checklist: list[ChecklistItemOut]
    checklist_open: int
    last_sign_off: SignOffOut | None
    can_sign_off: bool


class ScopeItemOut(BaseModel):
    id: UUID
    display_id: str | None
    title: str
    status: str | None


class ScopeListOut(BaseModel):
    kind: ScopeKind
    total: int
    items: list[ScopeItemOut]


class ChecklistCreateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class ChecklistUpdateRequest(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=500)
    done: bool | None = None


class SignOffRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    # Needed when the checklist is unfinished or a critical defect is open.
    override_reason: str | None = Field(default=None, max_length=2000)
