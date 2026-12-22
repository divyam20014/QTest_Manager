from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

# ADR-118: 'Retest' can be chosen when creating or updating a run (the defect retest
# endpoint creates such runs too).
RunType = Literal["Regression", "Sanity", "Smoke", "Retest"]
RunTypeInput = RunType
RunCaseStatus = Literal["pending", "in_progress", "passed", "failed", "blocked", "ignored"]
Verdict = Literal["pass", "fail", "ignore"]

# ADR-123: a run-case due date must be a plausible calendar date.
DUE_DATE_MIN = date(2000, 1, 1)
DUE_DATE_MAX = date(2100, 12, 31)


def _check_due_date(value: date | None) -> date | None:
    if value is not None and not (DUE_DATE_MIN <= value <= DUE_DATE_MAX):
        raise ValueError("due_date must be between 2000-01-01 and 2100-12-31")
    return value


class TestRunCreateRequest(BaseModel):
    name: str = Field(min_length=3)
    run_type: RunTypeInput
    test_case_ids: list[UUID] = Field(min_length=1)
    # ADR-097: default False keeps the current behaviour.
    exclude_quarantined: bool = False
    # ADR-123: optional due date applied to every case bundled by this request.
    due_date: date | None = None
    # ADR-152: what the run is run against. Required only when the organization says so.
    environment_id: UUID | None = None
    build_id: UUID | None = None
    # Taken from the build when the build belongs to a release.
    release_id: UUID | None = None

    _v_due = field_validator("due_date")(_check_due_date)


class TestRunUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=3)
    run_type: RunTypeInput | None = None
    # ADR-152: send null to clear. Allowed until the run is finished.
    environment_id: UUID | None = None
    build_id: UUID | None = None
    release_id: UUID | None = None


class TestRunCaseAddRequest(BaseModel):
    test_case_ids: list[UUID] = Field(min_length=1)
    # Pass 5 item 2 (parameterized execution): for a test case id that has
    # an associated TestDataSet, list which row ids to bundle -- one
    # TestRunCase per selected row. A test case id with no entry here (or
    # an empty list) bundles once, unparameterized, exactly as before --
    # fully backward compatible with every existing caller.
    data_row_ids: dict[UUID, list[UUID]] = Field(default_factory=dict)
    exclude_quarantined: bool = False
    due_date: date | None = None

    _v_due = field_validator("due_date")(_check_due_date)


class TestRunCaseAssignRequest(BaseModel):
    # ADR-123: `assigned_to` and `due_date` are independent. A body that names only
    # `due_date` leaves the assignee alone; a body without `due_date` leaves the due date
    # alone; `null` clears. (A body that names neither still clears the assignee, as before.)
    assigned_to: UUID | None = None
    due_date: date | None = None

    _v_due = field_validator("due_date")(_check_due_date)


class TestRunCaseBulkAssignRequest(BaseModel):
    """ADR-154: the same rules as assigning one case. Only what is sent is changed; null clears."""

    test_run_case_ids: list[UUID] = Field(min_length=1, max_length=500)
    assigned_to: UUID | None = None
    due_date: date | None = None

    _v_due = field_validator("due_date")(_check_due_date)

    @model_validator(mode="after")
    def _something_to_change(self) -> "TestRunCaseBulkAssignRequest":
        if not ({"assigned_to", "due_date"} & self.model_fields_set):
            raise ValueError("Send assigned_to, due_date or both")
        return self


class VerdictRequest(BaseModel):
    verdict: Verdict
    # ADR-116: what actually happened. Required for `fail` when the
    # REQUIRE_ACTUAL_RESULT_ON_FAIL setting is on; optional otherwise.
    actual_result: str | None = Field(default=None, max_length=10_000)


class BlockRunCaseRequest(BaseModel):
    # ADR-070: a reason is mandatory when blocking a case.
    reason: str = Field(min_length=3, max_length=1000)
    actual_result: str | None = Field(default=None, max_length=10_000)


class ExecutionStepOut(BaseModel):
    id: UUID
    test_case_version_step_id: UUID
    step_number: int
    action: str
    expected: str
    verdict: Verdict | None
    opened_at: datetime | None
    closed_at: datetime | None
    duration_ms: int | None
    executed_by: UUID | None
    actual_result: str | None = None


class TestRunCaseOut(BaseModel):
    id: UUID
    test_case_id: UUID
    test_case_version_id: UUID
    title: str
    status: RunCaseStatus
    blocked_reason: str | None = None
    assigned_to: UUID | None
    due_date: date | None = None
    started_at: datetime | None
    completed_at: datetime | None
    step_count: int
    passed_count: int
    failed_count: int
    ignored_count: int
    # ADR-115: execution record fields (never on the test case definition).
    actual_result: str | None = None
    executed_by: UUID | None = None
    executed_at: datetime | None = None


class TestRunOut(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    run_type: RunType
    executed_by: UUID
    created_at: datetime
    finished_at: datetime | None
    paused_at: datetime | None
    original_run_id: UUID | None = None
    environment_id: UUID | None = None
    environment_name: str | None = None
    build_id: UUID | None = None
    build_name: str | None = None
    release_id: UUID | None = None
    release_name: str | None = None
    # Audit F7: the allocation that owns this run, when it was made by allocating repository cases.
    allocation_id: UUID | None = None
    allocation_name: str | None = None
    cases: list[TestRunCaseOut]


class TestRunSummaryOut(BaseModel):
    """Lighter-weight shape for list views (no per-case rollups, which
    to_out()'s N+1-style queries make too costly to run per row in a list)."""

    id: UUID
    project_id: UUID
    name: str
    run_type: RunType
    executed_by: UUID
    created_at: datetime
    finished_at: datetime | None
    paused_at: datetime | None
    case_count: int
    environment_id: UUID | None = None
    environment_name: str | None = None
    build_id: UUID | None = None
    build_name: str | None = None
    release_id: UUID | None = None
    release_name: str | None = None
    allocation_id: UUID | None = None
    allocation_name: str | None = None


class RunCaseContextOut(BaseModel):
    """Everything the Execution Console needs to render context around the
    steps it fetches separately -- run/project/case identity, not just the
    step list (FR-EXEC's execution console display requirements)."""

    run_id: UUID
    run_name: str
    run_finished: bool
    run_paused: bool
    project_id: UUID
    project_name: str
    test_case_id: UUID
    test_case_title: str
    priority: str
    version_number: int
    assignee_id: UUID | None
    assignee_name: str | None
    due_date: date | None = None
    status: RunCaseStatus
    blocked_reason: str | None = None
    # Pass 5 item 2: when this run case was bundled from a specific
    # TestDataSetRow, the row's name + raw key/value parameters, so the
    # executor knows which data to use.
    data_row_id: UUID | None = None
    data_row_name: str | None = None
    data_row_values: dict | None = None
    # ADR-169: where the case came from when it was allocated from the repository.
    allocation_id: UUID | None = None
    allocation_name: str | None = None
    source_repo_version: int | None = None
    repo_current_version: int | None = None


class TestRunSummaryListResponse(BaseModel):
    """One page of runs across projects (`GET /test-runs`) with the total that match."""

    items: list[TestRunSummaryOut]
    total: int
