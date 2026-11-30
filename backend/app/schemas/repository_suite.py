from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

SuiteName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
MAX_SUITE_CASES = 2000


class SuiteCreate(BaseModel):
    name: SuiteName
    description: str | None = Field(default=None, max_length=1000)
    collection: Label | None = None
    test_case_ids: list[UUID] = Field(default_factory=list, max_length=MAX_SUITE_CASES)
    note: str | None = Field(default=None, max_length=500)


class SuiteUpdate(BaseModel):
    """Name, description and collection do not make a new version: only the test cases do."""

    name: SuiteName | None = None
    description: str | None = Field(default=None, max_length=1000)
    collection: Label | None = None


class SuiteCasesSet(BaseModel):
    """The whole ordered list of test cases. A different list is a new version."""

    test_case_ids: list[UUID] = Field(max_length=MAX_SUITE_CASES)
    note: str | None = Field(default=None, max_length=500)
    # The version the caller read; omit to skip the check.
    expected_version: int | None = None


class RestoreVersion(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class SuiteCaseOut(BaseModel):
    position: int
    test_case_id: UUID
    display_id: str | None
    title: str | None
    priority: str | None
    status: str | None
    # Why a case cannot be allocated now: missing (deleted), archived, or its status.
    problem: str | None
    allocatable: bool


class SuiteSummary(BaseModel):
    id: UUID
    name: str
    description: str | None
    collection: str | None
    current_version: int
    case_count: int
    allocatable_count: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SuiteDetail(SuiteSummary):
    version_number: int
    cases: list[SuiteCaseOut]
    # Set when the cases shown are those of an older version.
    is_current: bool = True


class SuiteListResponse(BaseModel):
    items: list[SuiteSummary]
    total: int
    page: int
    page_size: int


class SuiteVersionOut(BaseModel):
    version_number: int
    case_count: int
    note: str | None
    created_by: UUID
    created_by_name: str | None
    created_at: datetime


class SuiteCompare(BaseModel):
    from_version: int
    to_version: int
    added: list[SuiteCaseOut]
    removed: list[SuiteCaseOut]
    reordered: bool
    unchanged: int


class CollectionOut(BaseModel):
    name: str | None
    suite_count: int
