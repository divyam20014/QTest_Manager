"""Capability handlers (ADR-229): what each agent capability does when it runs.

A handler gets a RunContext, reads what it needs through tools, asks the model
through the gateway, and returns its result. The result has the same shape the
synchronous endpoints returned before ADR-229, so the screens show it unchanged.

Each handler returns (status, result): status is completed or
completed_with_warnings. Partial progress is kept on `ctx.partial` so the
runner can save it if a later step fails.

`PRECHECKS` run when the request is made, before anything is queued: a request
that cannot succeed (for example, a requirement with no earlier version to compare)
is refused at once instead of failing in the queue a minute later.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.ai import prompts
from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.errors import ConflictError
from app.services import requirement_service, test_case_service
from app.services.ai import (
    copilot,
    defects,
    domain,
    policy_documents,
    premium_validation,
    report_delivery,
    workflows,
)
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.runtime import RunContext

ROOT_CAUSE_TAXONOMY = [
    "requirements_gap",
    "code_defect",
    "design_flaw",
    "test_data_issue",
    "environment_issue",
    "third_party_integration",
    "other",
]

# The `ai_usage_logs.action` each capability meters under (kept from before ADR-229, so
# usage history and reports stay continuous).
USAGE_ACTIONS = {
    "generate_test_cases": "generate_test_cases",
    "review_test_case": "review_test_case",
    "analyze_requirement_change": "analyze_requirement_change",
    "assistant_query": "assistant_query",
    "suggest_root_cause": "defect_root_cause_suggested",
}

Result = tuple[str, dict[str, Any]]


def _audit(
    ctx: RunContext, action: str, entity_type: str, entity_id: UUID, **metadata: Any
) -> None:
    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        # ADR-236: the provider that answered, which may be an external one.
        metadata={**metadata, "provider": ctx.answered_by, "execution_id": str(ctx.execution.id)},
    )
    ctx.commit()


def _status(ctx: RunContext) -> str:
    return "completed_with_warnings" if ctx.warnings else "completed"


# --- AI Test Architect ---------------------------------------------------------------------


def generate_test_cases(ctx: RunContext) -> Result:
    requirement_id = ctx.execution.target_id
    assert requirement_id is not None
    max_cases = min(
        int(ctx.execution.input.get("max_cases", 3)), get_settings().ai_max_cases_per_request
    )
    requirement, req_out = ctx.use_tool("read_requirement", requirement_id=requirement_id)

    ctx.progress("Writing test cases")
    answer = ctx.call_model(
        task="generate_test_cases",
        prompt=prompts.build_generate_prompt(requirement.title, req_out.description, max_cases),
        contract=prompts.GenerateOut,
        schema=prompts.GENERATE_SCHEMA,
        max_tokens=max_tokens_for("generate_test_cases"),
    )

    created: list[dict] = []
    ctx.partial = {"items": created, **ctx.token_fields()}
    suggestions = answer.items[:max_cases]
    for n, suggestion in enumerate(suggestions, start=1):
        title = suggestion.title.strip()[:500]
        steps = [(s.action, s.expected) for s in suggestion.steps if s.action.strip()]
        if len(title) < 5 or not steps:
            ctx.warnings.append(f"Skipped suggestion {n}: it had no usable title or steps.")
            continue
        ctx.progress(f"Saving draft {n} of {len(suggestions)}")
        draft = ctx.use_tool(
            "create_test_case_draft",
            project_id=requirement.project_id,
            title=title,
            description=suggestion.description,
            steps=steps,
            preconditions=suggestion.preconditions,
            test_data=suggestion.test_data,
            expected_result=suggestion.expected_result,
            scenario_type=suggestion.scenario_type,
        )
        if draft.warning and draft.warning not in ctx.warnings:
            ctx.warnings.append(draft.warning)
        ctx.use_tool("link_test_case", requirement_id=requirement_id, test_case_id=draft.entity_id)
        ctx.tenant_context()
        case = test_case_service.get_test_case(
            ctx.db, ctx.actor.tenant_id, ctx.actor.role_code, ctx.actor.user_id, draft.entity_id
        )
        created.append(test_case_service.to_out(ctx.db, case).model_dump(mode="json"))
        ctx.partial = {"items": created, **ctx.token_fields()}
    if not suggestions:
        ctx.warnings.append("The model suggested no test cases for this requirement.")

    _audit(
        ctx,
        "ai.test_cases_generated",
        "requirement",
        requirement_id,
        count=len(created),
        total_tokens=ctx.token_fields()["total_tokens"],
    )
    return _status(ctx), {"items": created, **ctx.token_fields()}


def review_test_case(ctx: RunContext) -> Result:
    test_case_id = ctx.execution.target_id
    assert test_case_id is not None
    case = ctx.use_tool("read_test_case", test_case_id=test_case_id)
    ctx.progress("Reviewing the test case")
    answer = ctx.call_model(
        task="review_test_case",
        prompt=prompts.build_review_prompt(
            case.title,
            case.description,
            [prompts.ReviewStep(action=s.action, expected=s.expected) for s in case.steps],
        ),
        contract=prompts.ReviewOut,
        schema=prompts.REVIEW_SCHEMA,
        max_tokens=max_tokens_for("review_test_case"),
    )
    suggestions = [{"category": s.category, "message": s.message} for s in answer.items]
    _audit(
        ctx,
        "ai.test_case_reviewed",
        "test_case",
        test_case_id,
        suggestion_count=len(suggestions),
        total_tokens=ctx.token_fields()["total_tokens"],
    )
    return _status(ctx), {"suggestions": suggestions, **ctx.token_fields()}


def _precheck_change(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, target_id: UUID
) -> None:
    versions = requirement_service.list_versions(db, tenant_id, role_code, user_id, target_id)
    if len(versions) < 2:
        raise ConflictError("Requirement has no prior version to compare against")


def analyze_requirement_change(ctx: RunContext) -> Result:
    requirement_id = ctx.execution.target_id
    assert requirement_id is not None
    versions = ctx.use_tool("read_requirement_versions", requirement_id=requirement_id)
    if len(versions) < 2:
        raise ConflictError("Requirement has no prior version to compare against")
    new_version, old_version = versions[0], versions[1]
    linked = ctx.use_tool("read_linked_test_cases", requirement_id=requirement_id)
    base = {
        "old_version_number": old_version.version_number,
        "new_version_number": new_version.version_number,
    }
    if not linked:
        # Nothing to assess: no model call, nothing metered.
        return "completed", {**base, "findings": [], **ctx.token_fields()}

    ctx.progress(f"Checking {len(linked)} linked test case(s)")
    candidates = [
        prompts.ChangeImpactCandidate(index=i, title=lt.test_case_title)
        for i, lt in enumerate(linked, start=1)
    ]
    answer = ctx.call_model(
        task="analyze_requirement_change",
        prompt=prompts.build_change_impact_prompt(
            old_version.title,
            old_version.description,
            new_version.title,
            new_version.description,
            candidates,
        ),
        contract=prompts.ChangeImpactOut,
        schema=prompts.CHANGE_IMPACT_SCHEMA,
        max_tokens=max_tokens_for("analyze_requirement_change") * len(candidates) + 100,
    )
    by_index = {f.index: f for f in answer.items}
    missing = [i for i in range(1, len(linked) + 1) if i not in by_index]
    if missing:
        ctx.warnings.append(f"The model gave no assessment for {len(missing)} test case(s).")
    findings = [
        {
            "test_case_id": str(lt.test_case_id),
            "test_case_title": lt.test_case_title,
            "needs_review": by_index[i].needs_review if i in by_index else False,
            "reason": by_index[i].reason if i in by_index else "No assessment returned.",
        }
        for i, lt in enumerate(linked, start=1)
    ]
    _audit(
        ctx,
        "ai.requirement_change_analyzed",
        "requirement",
        requirement_id,
        old_version=old_version.version_number,
        new_version=new_version.version_number,
        flagged_count=sum(1 for f in findings if f["needs_review"]),
    )
    return _status(ctx), {**base, "findings": findings, **ctx.token_fields()}


# --- QA Manager Copilot ---------------------------------------------------------------------


def assistant_query(ctx: RunContext) -> Result:
    question = str(ctx.execution.input["question"])
    context = ctx.use_tool("search_tenant_data", question=question)
    ctx.progress("Writing the answer")
    answer = ctx.call_model(
        task="assistant_query",
        prompt=prompts.build_assistant_prompt(question, context),
        contract=prompts.AssistantOut,
        schema=prompts.ASSISTANT_SCHEMA,
        max_tokens=max_tokens_for("assistant_query"),
    )
    _audit(
        ctx,
        "ai.assistant_queried",
        "user",
        ctx.actor.user_id,
        total_tokens=ctx.token_fields()["total_tokens"],
    )
    return _status(ctx), {"answer": answer.answer, **ctx.token_fields()}


# --- AI Defect Intelligence -----------------------------------------------------------------


def suggest_root_cause(ctx: RunContext) -> Result:
    defect_id = ctx.execution.target_id
    assert defect_id is not None
    defect = ctx.use_tool("read_defect", defect_id=defect_id)
    ctx.progress("Analysing the defect")
    answer = ctx.call_model(
        task="suggest_root_cause",
        prompt=prompts.build_root_cause_prompt(
            title=defect.title,
            description=defect.description or "",
            actual_result=defect.actual_result,
            expected_result=defect.expected_result,
            environment=defect.environment,
            severity=defect.severity,
            taxonomy=ROOT_CAUSE_TAXONOMY,
        ),
        contract=prompts.RootCauseOut,
        schema=prompts.root_cause_schema(ROOT_CAUSE_TAXONOMY),
        max_tokens=max_tokens_for("suggest_root_cause"),
    )
    # Never trust the model's category blindly: it must be one the app knows.
    category = answer.category if answer.category in ROOT_CAUSE_TAXONOMY else "other"
    if category != answer.category:
        ctx.warnings.append("The model chose a category outside the list; shown as 'other'.")
    _audit(
        ctx,
        "ai.defect_root_cause_suggested",
        "defect",
        defect_id,
        suggested_category=category,
        total_tokens=ctx.token_fields()["total_tokens"],
    )
    return _status(ctx), {
        "category": category,
        "reasoning": answer.reasoning,
        "next_steps": answer.next_steps,
        **ctx.token_fields(),
    }


HANDLERS: dict[str, Callable[[RunContext], Result]] = {
    "generate_test_cases": generate_test_cases,
    "review_test_case": review_test_case,
    "analyze_requirement_change": analyze_requirement_change,
    "assistant_query": assistant_query,
    "suggest_root_cause": suggest_root_cause,
    # ADR-231
    "brd_to_drafts": workflows.brd_to_drafts,
    "check_requirement": domain.check_requirement,
    "answer_domain_question": domain.answer_domain_question,
    "validate_premium": premium_validation.validate_premium,
    "compare_insurer_quotes": premium_validation.compare_insurer_quotes,
    "validate_policy_document": policy_documents.validate_policy_document,
    # ADR-233
    "analyze_defect": defects.analyze_defect,
    "qa_status_report": copilot.qa_status_report,
}

# ADR-233: run by the runner when a capability's execution finishes, inside the same
# transaction (a scheduled status report notifies its recipients).
FINISH_HOOKS: dict[str, Callable[[Session, Any], Any]] = {
    "qa_status_report": report_delivery.deliver,
}

PRECHECKS: dict[str, Callable[[Session, UUID, str, UUID, UUID], None]] = {
    "analyze_requirement_change": _precheck_change,
}
