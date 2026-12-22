from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.execution import RunTypeInput, _check_due_date


class TestSuiteCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    description: str | None = None
    test_case_ids: list[UUID] = Field(default_factory=list)


class TestSuiteUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    description: str | None = None


class TestSuiteCaseSetRequest(BaseModel):
    test_case_ids: list[UUID] = Field(default_factory=list)


class TestSuiteOut(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    description: str | None
    created_at: datetime
    test_case_ids: list[UUID] = Field(default_factory=list)


class CreateRunFromSuiteRequest(BaseModel):
    name: str = Field(min_length=3)
    run_type: RunTypeInput
    exclude_quarantined: bool = False
    # The same run context as a run made by hand (ADR-123, ADR-152).
    due_date: date | None = None
    environment_id: UUID | None = None
    build_id: UUID | None = None
    release_id: UUID | None = None

    _v_due = field_validator("due_date")(_check_due_date)
