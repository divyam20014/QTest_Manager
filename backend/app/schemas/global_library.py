from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

Priority = Literal["Low", "Medium", "High", "Critical"]
AutomationStatus = Literal["Manual", "Automated", "Candidate for Automation"]


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class GlobalStep(BaseModel):
    action: str = Field(min_length=1, max_length=4000)
    expected: str = Field(min_length=1, max_length=4000)
    test_data: str | None = Field(default=None, max_length=4000)


class GlobalStepOut(GlobalStep):
    step_number: int


class _Position(BaseModel):
    domain: str = Field(min_length=1, max_length=120)
    product: str | None = Field(default=None, max_length=120)
    sub_product: str | None = Field(default=None, max_length=120)
    module: str | None = Field(default=None, max_length=120)
    submodule: str | None = Field(default=None, max_length=120)

    @field_validator("domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Domain is required")
        return value

    @field_validator("product", "sub_product", "module", "submodule")
    @classmethod
    def _optional(cls, value: str | None) -> str | None:
        return _clean(value)


class _Content(BaseModel):
    title: str = Field(min_length=5, max_length=255)
    description: str = Field(default="", max_length=20000)
    priority: Priority
    test_type: str | None = Field(default=None, max_length=120)
    severity: str | None = Field(default=None, max_length=120)
    automation_status: AutomationStatus | None = "Manual"
    environment: str | None = Field(default=None, max_length=255)
    requirement_ref: str | None = Field(default=None, max_length=500)
    scenario_id: str | None = Field(default=None, max_length=120)
    scenario_description: str | None = Field(default=None, max_length=4000)
    prerequisite: str | None = Field(default=None, max_length=4000)
    test_data: str | None = Field(default=None, max_length=4000)
    postconditions: str | None = Field(default=None, max_length=4000)
    expected_result: str | None = Field(default=None, max_length=4000)
    steps: list[GlobalStep] = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Title needs at least 5 characters")
        return value


class GlobalCaseCreateRequest(_Position, _Content):
    """Platform Admin: a new library case (version 1, a draft)."""


class GlobalCaseUpdateRequest(BaseModel):
    """Platform Admin: changes the draft version. On a published case with no draft this
    opens a new draft version first. Only the fields sent change."""

    domain: str | None = Field(default=None, min_length=1, max_length=120)
    product: str | None = Field(default=None, max_length=120)
    sub_product: str | None = Field(default=None, max_length=120)
    module: str | None = Field(default=None, max_length=120)
    submodule: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, min_length=5, max_length=255)
    description: str | None = Field(default=None, max_length=20000)
    priority: Priority | None = None
    test_type: str | None = Field(default=None, max_length=120)
    severity: str | None = Field(default=None, max_length=120)
    automation_status: AutomationStatus | None = None
    environment: str | None = Field(default=None, max_length=255)
    requirement_ref: str | None = Field(default=None, max_length=500)
    scenario_id: str | None = Field(default=None, max_length=120)
    scenario_description: str | None = Field(default=None, max_length=4000)
    prerequisite: str | None = Field(default=None, max_length=4000)
    test_data: str | None = Field(default=None, max_length=4000)
    postconditions: str | None = Field(default=None, max_length=4000)
    expected_result: str | None = Field(default=None, max_length=4000)
    steps: list[GlobalStep] | None = Field(default=None, min_length=1, max_length=200)


class GlobalVersionOut(BaseModel):
    id: UUID
    version_number: int
    status: str
    title: str
    description: str
    priority: str
    test_type: str | None
    severity: str | None
    automation_status: str | None
    environment: str | None
    requirement_ref: str | None
    scenario_id: str | None
    scenario_description: str | None
    prerequisite: str | None
    test_data: str | None
    postconditions: str | None
    expected_result: str | None
    steps: list[GlobalStepOut]
    created_at: datetime
    published_at: datetime | None


class GlobalCaseSummary(BaseModel):
    """One row of a library list: the case and its current (published) content."""

    id: UUID
    display_id: str
    status: str
    domain: str
    product: str | None
    sub_product: str | None
    module: str | None
    submodule: str | None
    title: str
    priority: str
    test_type: str | None
    severity: str | None
    automation_status: str | None
    version_number: int | None
    step_count: int
    updated_at: datetime


class GlobalCaseDetail(BaseModel):
    id: UUID
    display_id: str
    status: str
    domain: str
    product: str | None
    sub_product: str | None
    module: str | None
    submodule: str | None
    current_version: GlobalVersionOut | None
    # Platform Admin only; a tenant gets the published version alone.
    draft_version: GlobalVersionOut | None = None
    versions: list[GlobalVersionOut] = []
    created_at: datetime
    updated_at: datetime


class GlobalCaseListResponse(BaseModel):
    items: list[GlobalCaseSummary]
    total: int
    page: int
    page_size: int


class FacetCount(BaseModel):
    name: str
    count: int


class ProductFacet(BaseModel):
    domain: str
    name: str
    count: int


class ModuleFacet(BaseModel):
    domain: str
    product: str | None
    name: str
    count: int


class GlobalFacets(BaseModel):
    domains: list[FacetCount]
    products: list[ProductFacet]
    modules: list[ModuleFacet]
    priorities: list[FacetCount]
    test_types: list[FacetCount]
