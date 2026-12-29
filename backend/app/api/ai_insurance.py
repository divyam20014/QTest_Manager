"""Premium plans and insurance validation routes (ADR-232).

Premium plans follow the insurance rule routes (ADR-230): organization-level permission
here, checked again in the service with maker-checker for decisions. The three checks run
in the background like every agent action (ADR-229): `202 Accepted` with an execution the
screen follows. A request that cannot succeed (no approved plan applies, a document the
user cannot see) is refused at once instead of failing in the queue.
"""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, get_current_context, require_permission
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.core.responses import envelope
from app.schemas.ai_insurance import (
    DocumentFieldOut,
    DocumentValidationRequest,
    PlanCheckRequest,
    PlanTryRequest,
    PremiumPlanCreate,
    PremiumPlanUpdate,
    PremiumPlanVersionDraft,
    PremiumValidationRequest,
    QuoteComparisonRequest,
)
from app.schemas.ai_knowledge import DecisionRequest
from app.schemas.ai_platform import ExecutionOut
from app.services.ai import executions, insurance_fields, knowledge, premium_plans
from app.services.ai.caller import from_context

router = APIRouter(tags=["ai-insurance"])


def _dump(model) -> dict:
    return envelope(model.model_dump(mode="json"))


def _accepted(response: Response, execution: ExecutionOut) -> dict:
    response.status_code = 200 if execution.reused else 202
    return envelope(execution.model_dump(mode="json"))


# --- premium plans -------------------------------------------------------------------------


@router.post("/ai/premium-plans/check-definition")
def check_definition(
    data: PlanCheckRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
) -> dict:
    return _dump(premium_plans.check_definition(data.definition))


@router.get("/ai/premium-plans")
def list_plans(
    search: str | None = Query(default=None, max_length=200),
    awaiting_approval: bool = Query(default=False),
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    items = premium_plans.list_plans(
        db, from_context(ctx), search=search, awaiting_approval=awaiting_approval
    )
    return envelope([i.model_dump(mode="json") for i in items])


@router.post("/ai/premium-plans", status_code=201)
def create_plan(
    data: PremiumPlanCreate,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(premium_plans.create_plan(db, from_context(ctx), data))


@router.get("/ai/premium-plans/{premium_plan_id}")
def get_plan(
    premium_plan_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(premium_plans.get_plan(db, from_context(ctx), premium_plan_id))


@router.patch("/ai/premium-plans/{premium_plan_id}")
def update_plan(
    premium_plan_id: UUID,
    data: PremiumPlanUpdate,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(premium_plans.update_plan(db, from_context(ctx), premium_plan_id, data))


@router.post("/ai/premium-plans/{premium_plan_id}/versions", status_code=201)
def create_version(
    premium_plan_id: UUID,
    data: PremiumPlanVersionDraft,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(premium_plans.create_version(db, from_context(ctx), premium_plan_id, data))


@router.put("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}")
def update_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    data: PremiumPlanVersionDraft,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        premium_plans.update_version(db, from_context(ctx), premium_plan_id, plan_version_id, data)
    )


@router.delete("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}", status_code=204)
def delete_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> Response:
    premium_plans.delete_version(db, from_context(ctx), premium_plan_id, plan_version_id)
    return Response(status_code=204)


@router.post("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}/submit")
def submit_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        premium_plans.submit_version(db, from_context(ctx), premium_plan_id, plan_version_id)
    )


@router.post("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}/approve")
def approve_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    data: DecisionRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.approve")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        premium_plans.approve_version(
            db, from_context(ctx), premium_plan_id, plan_version_id, data.note
        )
    )


@router.post("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}/reject")
def reject_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    data: DecisionRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.approve")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        premium_plans.reject_version(
            db, from_context(ctx), premium_plan_id, plan_version_id, data.note
        )
    )


@router.post("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}/retire")
def retire_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    data: DecisionRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.approve")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        premium_plans.retire_version(
            db, from_context(ctx), premium_plan_id, plan_version_id, data.note
        )
    )


@router.post("/ai/premium-plans/{premium_plan_id}/versions/{plan_version_id}/try")
def try_version(
    premium_plan_id: UUID,
    plan_version_id: UUID,
    data: PlanTryRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        premium_plans.try_version(
            db, from_context(ctx), premium_plan_id, plan_version_id, data.inputs
        )
    )


# --- checks --------------------------------------------------------------------------------


@router.get("/ai/insurance/document-fields")
def document_fields(
    ctx: SessionContext = Depends(require_permission("ai.knowledge.view")),
) -> dict:
    return envelope(
        [
            DocumentFieldOut(
                key=f.key, label=f.label, group=f.group, type=f.type, labels=list(f.labels)
            ).model_dump()
            for f in insurance_fields.FIELDS
        ]
    )


@router.post(
    "/ai/insurance/premium-validation",
    status_code=202,
    dependencies=[Depends(require_permission("ai.rules.view"))],
)
@limiter.limit("20/minute")
def validate_premium(
    body: PremiumValidationRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    caller = from_context(ctx)
    premium_plans.choose(
        db, caller, plan_key=body.plan_key, as_of=body.as_of or date.today(), facts=body.facts
    )
    for stage in body.stages:
        if stage.source_id is not None:
            knowledge.get_source_row(db, caller, stage.source_id)
    data = body.model_dump(mode="json", exclude_none=True)
    execution = executions.start_execution(db, ctx, "validate_premium", None, data)
    return _accepted(response, execution)


@router.post(
    "/ai/insurance/quote-comparison",
    status_code=202,
    dependencies=[Depends(require_permission("ai.rules.view"))],
)
@limiter.limit("20/minute")
def compare_quotes(
    body: QuoteComparisonRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    data = body.model_dump(mode="json", exclude_none=True)
    execution = executions.start_execution(db, ctx, "compare_insurer_quotes", None, data)
    return _accepted(response, execution)


@router.post(
    "/ai/insurance/document-validation",
    status_code=202,
    dependencies=[Depends(require_permission("ai.knowledge.view"))],
)
@limiter.limit("20/minute")
def validate_documents(
    body: DocumentValidationRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    caller = from_context(ctx)
    for doc in body.documents:
        knowledge.get_source_row(db, caller, doc.source_id)
    data = body.model_dump(mode="json", exclude_none=True)
    execution = executions.start_execution(db, ctx, "validate_policy_document", None, data)
    return _accepted(response, execution)
