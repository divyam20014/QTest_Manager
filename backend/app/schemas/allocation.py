from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

Priority = Literal["Low", "Medium", "High", "Critical"]
Strategy = Literal["none", "round_robin", "least_loaded", "manual"]
RunType = Literal["Regression", "Sanity", "Smoke", "Retest"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
MAX_ITEMS = 2000


class SuiteSelection(BaseModel):
    """A suite to allocate. `test_case_ids` allocates only those of its current version
    (a partial suite allocation); omit it for the whole suite."""

    suite_id: UUID
    test_case_ids: list[UUID] | None = Field(default=None, max_length=MAX_ITEMS)


class AssignmentPlan(BaseModel):
    """How the allocated cases are given to testers. `round_robin` deals them out in turn,
    `least_loaded` gives each to the tester with the fewest open cases (counting those just
    given), `manual` uses `manual` (repository case id to user id); `none` leaves them
    unassigned."""

    strategy: Strategy = "none"
    assignee_ids: list[UUID] = Field(default_factory=list, max_length=100)
    manual: dict[UUID, UUID] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> "AssignmentPlan":
        if self.strategy in ("round_robin", "least_loaded") and not self.assignee_ids:
            raise ValueError("choose at least one tester")
        if self.strategy == "manual" and not self.manual:
            raise ValueError("say which tester gets which test case")
        if len(set(self.assignee_ids)) != len(self.assignee_ids):
            raise ValueError("a tester is listed twice")
        return self


class AllocationCreate(BaseModel):
    project_id: UUID
    name: Name
    priority: Priority = "Medium"
    start_date: date | None = None
    due_date: date | None = None
    note: str | None = Field(default=None, max_length=1000)
    suites: list[SuiteSelection] = Field(default_factory=list, max_length=100)
    test_case_ids: list[UUID] = Field(default_factory=list, max_length=MAX_ITEMS)
    assignment: AssignmentPlan = Field(default_factory=AssignmentPlan)
    # Leave out test cases that cannot be allocated (not approved, archived) instead of refusing.
    skip_unavailable: bool = False
    run_type: RunType = "Regression"
    environment_id: UUID | None = None
    build_id: UUID | None = None
    release_id: UUID | None = None

    @model_validator(mode="after")
    def _checks(self) -> "AllocationCreate":
        if not self.suites and not self.test_case_ids:
            raise ValueError("choose at least one suite or test case")
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("the due date is before the start date")
        return self


class AllocationUpdate(BaseModel):
    name: Name | None = None
    priority: Priority | None = None
    start_date: date | None = None
    due_date: date | None = None
    note: str | None = Field(default=None, max_length=1000)


class AssignRequest(BaseModel):
    """Give unassigned items to testers. Omit `item_ids` for every unassigned item."""

    item_ids: list[UUID] | None = Field(default=None, max_length=MAX_ITEMS)
    assignment: AssignmentPlan


class ReassignRequest(BaseModel):
    """Move items to other testers: the ones named in `item_ids`, or all the open items of
    `from_user_id`. `assignment` says who gets them; strategy `none` takes them back
    (unassigned)."""

    item_ids: list[UUID] | None = Field(default=None, max_length=MAX_ITEMS)
    from_user_id: UUID | None = None
    assignment: AssignmentPlan
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _selects_something(self) -> "ReassignRequest":
        if not self.item_ids and self.from_user_id is None:
            raise ValueError("name the items, or the tester to take them from")
        return self


class Problem(BaseModel):
    test_case_id: UUID | None = None
    display_id: str | None = None
    message: str


class TesterLoad(BaseModel):
    user_id: UUID
    name: str
    given: int
    open_before: int
    open_after: int


class AllocationPreview(BaseModel):
    """What an allocation would do, computed without saving anything."""

    case_count: int
    excluded: list[Problem]
    copies_to_create: int
    copies_to_refresh: int
    copies_reused: int
    modules_to_create: int
    testers: list[TesterLoad]
    unassigned: int
    warnings: list[str]
    dry_run: bool = True


class ItemOut(BaseModel):
    id: UUID
    repo_case_id: UUID
    repo_display_id: str | None
    title: str | None
    repo_case_version: int
    # The repository's approved version now; larger than repo_case_version = newer available.
    repo_current_version: int | None
    suite_id: UUID | None
    suite_name: str | None
    suite_version: int | None
    project_case_id: UUID
    run_case_id: UUID
    status: str
    assignee_id: UUID | None
    assignee_name: str | None
    due_date: date | None
    executed_at: datetime | None
    overdue: bool
    assignments: int


class Progress(BaseModel):
    total: int
    pending: int
    in_progress: int
    passed: int
    failed: int
    blocked: int
    ignored: int
    unassigned: int
    overdue: int


class AllocationSummary(BaseModel):
    id: UUID
    project_id: UUID
    project_name: str | None
    name: str
    status: str
    priority: str
    start_date: date | None
    due_date: date | None
    test_run_id: UUID
    created_by: UUID
    created_by_name: str | None
    created_at: datetime
    progress: Progress
    testers: list[str]


class AllocationDetail(AllocationSummary):
    note: str | None
    items: list[ItemOut]
    # Set on a create: what was left out, copies made or refreshed, and heavy workloads.
    excluded: list[Problem] = []
    copies_created: int = 0
    copies_refreshed: int = 0
    warnings: list[str] = []


class AllocationList(BaseModel):
    items: list[AllocationSummary]
    total: int
    page: int
    page_size: int


class ChangeResult(BaseModel):
    changed: int
    skipped: list[Problem]
    allocation: AllocationDetail


class HistoryEntry(BaseModel):
    item_id: UUID
    repo_display_id: str | None
    title: str | None
    assignee_id: UUID
    assignee_name: str | None
    assigned_by: UUID
    assigned_by_name: str | None
    assigned_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    reason: str | None


class TesterOut(BaseModel):
    user_id: UUID
    name: str
    email: str
    open_cases: int
    overdue: int


class WorkloadRow(BaseModel):
    user_id: UUID
    name: str
    projects: list[str]
    open_cases: int
    in_progress: int
    overdue: int
    due_this_week: int
    completed_30d: int
    allocations: int


class WorkloadOut(BaseModel):
    testers: list[WorkloadRow]
    warn_over: int
