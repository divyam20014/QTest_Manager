"""Phase 6: allocations, work logs and the workload view."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, model_validator

Hours = Annotated[
    Decimal,
    Field(max_digits=5, decimal_places=2),
    AfterValidator(lambda hours: hours.quantize(Decimal("0.01"))),
]


class AllocationCreateRequest(BaseModel):
    user_id: UUID
    hours_per_week: Hours = Field(gt=0, le=168)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _dates(self) -> "AllocationCreateRequest":
        if self.end_date < self.start_date:
            raise ValueError("end_date cannot be before start_date")
        return self


class AllocationUpdateRequest(BaseModel):
    hours_per_week: Hours | None = Field(default=None, gt=0, le=168)
    start_date: date | None = None
    end_date: date | None = None


class OverAllocation(BaseModel):
    week_start: date
    allocated_hours: Decimal
    capacity_hours: Decimal


class AllocationOut(BaseModel):
    id: UUID
    project_id: UUID
    user_id: UUID
    user_name: str | None
    hours_per_week: Decimal
    start_date: date
    end_date: date
    # Weeks in which this person's allocations on every project add up to more than their capacity.
    warnings: list[OverAllocation] = []


class WorkLogCreateRequest(BaseModel):
    work_date: date
    hours: Hours = Field(ge=Decimal("0.25"), le=24)
    note: str | None = Field(default=None, max_length=1000)


class WorkLogUpdateRequest(BaseModel):
    work_date: date | None = None
    hours: Hours | None = Field(default=None, ge=Decimal("0.25"), le=24)
    note: str | None = Field(default=None, max_length=1000)


class WorkLogOut(BaseModel):
    id: UUID
    project_id: UUID
    task_id: UUID
    task_display_id: str | None
    task_title: str | None
    user_id: UUID
    user_name: str | None
    work_date: date
    hours: Decimal
    note: str | None
    created_at: datetime


class TaskTimeOut(BaseModel):
    """What anyone who can see the task may see: the total. Entries only for those allowed."""

    task_id: UUID
    total_hours: Decimal
    estimate_hours: Decimal | None
    entries: list[WorkLogOut]
    entries_hidden: bool


class WorkloadCell(BaseModel):
    week_start: date
    allocated_hours: Decimal
    logged_hours: Decimal


class WorkloadRow(BaseModel):
    user_id: UUID
    user_name: str | None
    capacity_hours: Decimal
    weeks: list[WorkloadCell]


class WorkloadOut(BaseModel):
    project_id: UUID
    week_starts: list[date]
    rows: list[WorkloadRow]
    # Only your own row, because you may not see the others'.
    own_only: bool
