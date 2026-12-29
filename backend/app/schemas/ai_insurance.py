"""Premium plans and insurance validation runs (ADR-232).

Amounts travel as strings ("16415.00"), never floats, so no value loses a paisa on the way
in or out. A number sent where an amount is expected is accepted and turned into its
string form.
"""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.ai_knowledge import RuleVersionStatus
from app.services.ai.premium import to_decimal

Component = Literal["od", "tp", "pa_cpa", "addon", "discount", "ncb", "gst", "other", "total"]
LineComponent = Literal["od", "tp", "pa_cpa", "addon", "discount", "ncb", "gst", "other"]
Stage = Literal["quotation", "proposal", "policy", "ledger"]
DocumentRole = Literal[
    "quotation", "proposal", "policy_schedule", "invoice", "endorsement", "cancellation"
]


def _amount(value: Any) -> str:
    number = to_decimal(value)
    if number is None:
        raise ValueError("must be an amount, such as 1234.50")
    return format(number, "f")


# --- premium plans -----------------------------------------------------------------------


class PremiumPlanCreate(BaseModel):
    key: str = Field(min_length=2, max_length=80, pattern=r"^[a-z][a-z0-9_.-]*$")
    name: str = Field(min_length=1, max_length=200)
    insurer: str | None = Field(default=None, max_length=120)
    product: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=5000)


class PremiumPlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    insurer: str | None = Field(default=None, max_length=120)
    product: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=5000)


class PremiumPlanVersionDraft(BaseModel):
    applicability: dict[str, Any] | None = None
    definition: dict[str, Any]
    effective_from: date
    effective_to: date | None = None
    knowledge_source_id: UUID | None = None
    source_page: int | None = Field(default=None, ge=1)
    change_note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _dates(self) -> "PremiumPlanVersionDraft":
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        return self


class PlanStepOut(BaseModel):
    key: str
    label: str
    component: Component | None
    formula: str


class PremiumPlanVersionOut(BaseModel):
    id: UUID
    plan_id: UUID
    version: int
    status: RuleVersionStatus
    applicability: dict[str, Any] | None
    applicability_text: str | None
    definition: dict[str, Any]
    steps: list[PlanStepOut]
    summary: dict[str, Any]
    effective_from: date
    effective_to: date | None
    knowledge_source_id: UUID | None
    knowledge_source_title: str | None = None
    source_page: int | None
    change_note: str | None
    created_by: UUID
    created_by_name: str | None = None
    created_at: datetime
    submitted_at: datetime | None
    decided_by: UUID | None
    decided_by_name: str | None = None
    decided_at: datetime | None
    decision_note: str | None
    retired_at: datetime | None
    can_decide: bool = False


class PremiumPlanOut(BaseModel):
    id: UUID
    key: str
    name: str
    insurer: str | None
    product: str | None
    description: str | None
    created_at: datetime
    updated_at: datetime
    current_version: int | None = None
    current_effective_to: date | None = None
    open_version: int | None = None
    open_status: RuleVersionStatus | None = None
    versions_count: int = 0


class PremiumPlanDetailOut(PremiumPlanOut):
    versions: list[PremiumPlanVersionOut]


class PlanCheckRequest(BaseModel):
    definition: Any


class PlanCheckOut(BaseModel):
    valid: bool
    error: str | None = None
    path: str | None = None
    summary: dict[str, Any] | None = None
    steps: list[PlanStepOut] = []


class PlanTryRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


# --- validation runs ---------------------------------------------------------------------


class PremiumLine(BaseModel):
    component: LineComponent
    label: str = Field(min_length=1, max_length=120)
    amount: str

    _check_amount = field_validator("amount", mode="before")(_amount)


class PremiumStage(BaseModel):
    stage: Stage
    label: str | None = Field(default=None, max_length=120)
    lines: list[PremiumLine] = Field(default_factory=list, max_length=60)
    total: str | None = None
    source_id: UUID | None = None

    @field_validator("total", mode="before")
    @classmethod
    def _total(cls, value: Any) -> str | None:
        return None if value in (None, "") else _amount(value)

    @model_validator(mode="after")
    def _given(self) -> "PremiumStage":
        if self.source_id is None and not self.lines and self.total is None:
            raise ValueError("a stage needs premium lines, a total, or a document")
        if self.source_id is not None and (self.lines or self.total is not None):
            raise ValueError("give either a document or the amounts for a stage, not both")
        return self


def _tolerance(value: Any) -> str:
    amount = _amount(value)
    if to_decimal(amount) < 0:  # type: ignore[operator]
        raise ValueError("the tolerance cannot be negative")
    return amount


class PremiumValidationRequest(BaseModel):
    plan_key: str | None = Field(default=None, max_length=80)
    as_of: date | None = None
    facts: dict[str, Any] = Field(default_factory=dict)
    stages: list[PremiumStage] = Field(default_factory=list, max_length=4)
    tolerance: str = "1.00"
    explain: bool = True

    _check_tolerance = field_validator("tolerance", mode="before")(_tolerance)

    @model_validator(mode="after")
    def _unique(self) -> "PremiumValidationRequest":
        names = [s.stage for s in self.stages]
        if len(names) != len(set(names)):
            raise ValueError("each stage can be given once")
        return self


class InsurerQuote(BaseModel):
    insurer: str = Field(min_length=1, max_length=120)
    plan_key: str | None = Field(default=None, max_length=80)
    lines: list[PremiumLine] = Field(min_length=1, max_length=60)
    total: str | None = None

    @field_validator("total", mode="before")
    @classmethod
    def _total(cls, value: Any) -> str | None:
        return None if value in (None, "") else _amount(value)


class QuoteComparisonRequest(BaseModel):
    quotes: list[InsurerQuote] = Field(min_length=2, max_length=6)
    facts: dict[str, Any] = Field(default_factory=dict)
    as_of: date | None = None
    tolerance: str = "1.00"
    explain: bool = True

    _check_tolerance = field_validator("tolerance", mode="before")(_tolerance)

    @model_validator(mode="after")
    def _unique(self) -> "QuoteComparisonRequest":
        names = [q.insurer.strip().casefold() for q in self.quotes]
        if len(names) != len(set(names)):
            raise ValueError("each insurer can be given once")
        return self


class DocumentToValidate(BaseModel):
    source_id: UUID
    role: DocumentRole | None = None  # default: the document's type


class DocumentValidationRequest(BaseModel):
    documents: list[DocumentToValidate] = Field(min_length=1, max_length=6)
    reference: dict[str, Any] = Field(default_factory=dict)
    fields: list[str] | None = Field(default=None, max_length=100)
    not_applicable: list[str] = Field(default_factory=list, max_length=100)
    use_model: bool = True

    @model_validator(mode="after")
    def _unique(self) -> "DocumentValidationRequest":
        ids = [d.source_id for d in self.documents]
        if len(ids) != len(set(ids)):
            raise ValueError("each document can be given once")
        return self


class DocumentFieldOut(BaseModel):
    key: str
    label: str
    group: str
    type: str
    labels: list[str]
