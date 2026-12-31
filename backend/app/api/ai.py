"""AI routes.

ADR-229: AI work runs in the background. The five feature routes keep their paths
and permissions, but answer `202 Accepted` with an execution instead of the result;
the screen follows it with `GET /ai/executions/{id}` until it finishes, and the
result has the same shape these routes returned before.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.ai.local_provider import model_status
from app.core.auth import (
    SessionContext,
    context_for_project,
    get_current_context,
    require_permission,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.rate_limit import limiter
from app.core.responses import envelope
from app.schemas.ai import AssistantQueryRequest, GenerateTestCasesRequest
from app.schemas.ai_drafts import BrdWorkflowRequest, DomainQuestionRequest, DraftDecisionRequest
from app.schemas.ai_platform import AgentSettingsUpdate, ExecutionOut, RunAgentRequest
from app.services import ai_service, project_service
from app.services.ai import (
    catalog,
    executions,
    external_routing,
    knowledge,
    registry,
    reviews,
)
from app.services.ai.caller import from_context

router = APIRouter(tags=["ai"])


def _accepted(response: Response, execution: ExecutionOut) -> dict:
    # A reused execution was already running: 200, nothing new was started.
    response.status_code = 200 if execution.reused else 202
    return envelope(execution.model_dump(mode="json"))


@router.post(
    "/requirements/{requirement_id}/generate-test-cases",
    status_code=202,
    dependencies=[
        Depends(require_permission("record.contribute")),
        Depends(require_permission("testcase.create")),
    ],
)
def generate_test_cases(
    requirement_id: UUID,
    req: GenerateTestCasesRequest,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    max_cases = min(req.max_cases, get_settings().ai_max_cases_per_request)
    execution = executions.start_execution(
        db, ctx, "generate_test_cases", requirement_id, {"max_cases": max_cases}
    )
    return _accepted(response, execution)


@router.post(
    "/test-cases/{test_case_id}/ai-review",
    status_code=202,
    dependencies=[Depends(require_permission("record.contribute"))],
)
def review_test_case(
    test_case_id: UUID,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    execution = executions.start_execution(db, ctx, "review_test_case", test_case_id, {})
    return _accepted(response, execution)


@router.post(
    "/requirements/{requirement_id}/analyze-change",
    status_code=202,
    dependencies=[Depends(require_permission("record.contribute"))],
)
def analyze_requirement_change(
    requirement_id: UUID,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    execution = executions.start_execution(
        db, ctx, "analyze_requirement_change", requirement_id, {}
    )
    return _accepted(response, execution)


@router.post("/ai/assistant/query", status_code=202)
@limiter.limit("20/minute")
def query_assistant(
    req: AssistantQueryRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    execution = executions.start_execution(
        db, ctx, "assistant_query", None, {"question": req.question}
    )
    return _accepted(response, execution)


# --- BRD workflow and domain expert (ADR-231) ----------------------------------------------------


def _start_brd(db: Session, ctx: SessionContext, body: BrdWorkflowRequest) -> ExecutionOut:
    source, _ = knowledge.read_for_agent(db, from_context(ctx), body.knowledge_source_id)
    if source.doc_type != "brd":
        raise ConflictError("Only a document of type BRD can be turned into drafts")
    if source.project_id is not None and body.project_id not in (None, source.project_id):
        raise ConflictError("This BRD belongs to another project")
    project_id = source.project_id or body.project_id
    if project_id is None:
        raise ValidationAppError(
            "Choose the project the drafts go into", fields={"project_id": "Required"}
        )
    project_service.get_project(db, ctx.tenant_id, ctx.org_role_code, ctx.user_id, project_id)
    if body.generate_test_cases:
        effective = context_for_project(db, ctx, project_id)
        if "testcase.create" not in effective.permissions:
            raise ForbiddenError("Missing permission: testcase.create")
    data = {
        "knowledge_source_id": str(source.id),
        "generate_test_cases": body.generate_test_cases,
        "cases_per_requirement": body.cases_per_requirement,
    }
    return executions.start_execution(db, ctx, "brd_to_drafts", project_id, data)


@router.post(
    "/ai/brd-workflows",
    status_code=202,
    dependencies=[Depends(require_permission("ai.agent.run"))],
)
@limiter.limit("10/minute")
def start_brd_workflow(
    body: BrdWorkflowRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    """Creates draft requirements and test cases from an extracted BRD (runs in turns)."""
    return _accepted(response, _start_brd(db, ctx, body))


@router.post(
    "/requirements/{requirement_id}/ai-domain-check",
    status_code=202,
    dependencies=[Depends(require_permission("ai.rules.view"))],
)
def check_requirement_against_rules(
    requirement_id: UUID,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    execution = executions.start_execution(db, ctx, "check_requirement", requirement_id, {})
    return _accepted(response, execution)


@router.post(
    "/ai/domain/questions",
    status_code=202,
    dependencies=[Depends(require_permission("ai.knowledge.view"))],
)
@limiter.limit("20/minute")
def ask_domain_question(
    body: DomainQuestionRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    data: dict = {"question": body.question}
    if body.project_id is not None:
        data["project_id"] = str(body.project_id)
    execution = executions.start_execution(db, ctx, "answer_domain_question", None, data)
    return _accepted(response, execution)


# --- Reviews (ADR-231) ---------------------------------------------------------------------------


@router.get("/ai/reviews")
def list_reviews(
    status: Literal["pending", "all"] = Query(default="pending"),
    project_id: UUID | None = Query(default=None),
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    items = reviews.list_batches(db, ctx, status=status, project_id=project_id)
    return envelope([i.model_dump(mode="json") for i in items])


@router.get("/ai/reviews/{execution_id}")
def get_review(
    execution_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(reviews.get_batch(db, ctx, execution_id).model_dump(mode="json"))


@router.post("/ai/reviews/decisions")
def decide_reviews(
    body: DraftDecisionRequest,
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    """Keep or discard drafts. Each one is checked on its own; the response lists what
    was decided and why anything was skipped."""
    result = reviews.decide(db, ctx, body.record_ids, body.decision)
    return envelope(result.model_dump(mode="json"))


@router.get("/ai/usage")
def get_ai_usage(
    ctx: SessionContext = Depends(require_permission("tenant.settings.manage")),
    db: Session = Depends(get_db),
) -> dict:
    summary = ai_service.get_usage_summary(db, ctx.tenant_id)
    return envelope(summary.model_dump(mode="json"))


@router.get("/ai/status")
def get_ai_status(
    ctx: SessionContext = Depends(require_permission("tenant.settings.manage")),
) -> dict:
    """ADR-228: whether the local model server is reachable and its model installed.
    ADR-236: `external` is each external provider's state and allowance left today."""
    return envelope({**model_status(), "external": external_routing.external_status()})


# --- agents (ADR-229) --------------------------------------------------------------------------


@router.get("/ai/agents")
def list_agents(
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope([a.model_dump(mode="json") for a in catalog.list_agents(db, ctx)])


@router.get("/ai/agents/{agent_key}")
def get_agent(
    agent_key: str,
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(catalog.get_agent(db, ctx, agent_key).model_dump(mode="json"))


@router.patch("/ai/agents/{agent_key}")
def update_agent(
    agent_key: str,
    body: AgentSettingsUpdate,
    ctx: SessionContext = Depends(require_permission("ai.agent.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(catalog.update_agent_settings(db, ctx, agent_key, body).model_dump(mode="json"))


@router.post("/ai/agents/{agent_key}/run", status_code=202)
@limiter.limit("30/minute")
def run_agent(
    agent_key: str,
    body: RunAgentRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    """Runs one of the agent's capabilities. The capability checks the same permissions
    as its feature route (for example, generating test cases needs testcase.create)."""
    if registry.agent_for_capability(body.capability).key != agent_key:
        raise NotFoundError(f"Agent '{agent_key}' has no capability '{body.capability}'")
    # Each capability's input is validated by the same model its feature route uses;
    # anything else in `input` is dropped.
    try:
        if body.capability == "generate_test_cases":
            requested = GenerateTestCasesRequest(**body.input).max_cases
            data: dict = {"max_cases": min(requested, get_settings().ai_max_cases_per_request)}
        elif body.capability == "assistant_query":
            data = {"question": AssistantQueryRequest(**body.input).question}
        elif body.capability == "brd_to_drafts":
            brd = BrdWorkflowRequest(**{**body.input, "project_id": body.target_id})
            return _accepted(response, _start_brd(db, ctx, brd))
        elif body.capability == "qa_status_report":
            release = body.input.get("release_id")
            data = {"release_id": str(UUID(str(release)))} if release else {}
        elif body.capability == "answer_domain_question":
            question = DomainQuestionRequest(**body.input)
            data = {"question": question.question}
            if question.project_id is not None:
                data["project_id"] = str(question.project_id)
        else:
            data = {}
    except (ValidationError, ValueError) as exc:
        if not isinstance(exc, ValidationError):
            raise ValidationAppError("Invalid input: release_id is not an id") from exc
        raise ValidationAppError(f"Invalid input: {exc.errors()[0].get('msg', 'invalid')}") from exc
    execution = executions.start_execution(db, ctx, body.capability, body.target_id, data)
    return _accepted(response, execution)


# --- executions (ADR-229) ----------------------------------------------------------------------


@router.get("/ai/executions")
def list_executions(
    scope: Literal["mine", "all"] = Query(default="mine"),
    status: str | None = Query(default=None, max_length=40),
    agent: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    """`scope=all` lists every run in the organization and needs ai.agent.manage.
    `status=active` means queued or running."""
    items, total = executions.list_executions(
        db, ctx, scope=scope, status=status, agent_key=agent, page=page, page_size=page_size
    )
    return envelope({"items": [i.model_dump(mode="json") for i in items], "total": total})


@router.get("/ai/executions/{execution_id}")
def get_execution(
    execution_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    """Your own runs, or any run with ai.agent.manage. No ai.agent.run needed, so a
    user whose permission was removed can still read what they started."""
    return envelope(executions.get_execution(db, ctx, execution_id).model_dump(mode="json"))


@router.post("/ai/executions/{execution_id}/cancel")
def cancel_execution(
    execution_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(executions.cancel_execution(db, ctx, execution_id).model_dump(mode="json"))
