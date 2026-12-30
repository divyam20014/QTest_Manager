"""QA Manager Copilot status reports (ADR-233).

Every figure comes from the existing report services (`status_figures`, through the
`read_status_figures` tool), called as the initiating user, so a report shows exactly what
that person's dashboards show. The model writes the summary, the
risks and the next actions over those figures. Prose that mentions a number the figures do
not hold is dropped and the figures are shown alone, with a warning (the ADR-232 guard).
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.ai import prompts
from app.core.audit import record_audit_event
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.premium_validation import _numbers
from app.services.ai.runtime import RunContext

_PROSE_LIMITS = {"summary": 900, "item": 300}


def figures_text(rows: list[dict[str, str]]) -> str:
    return "\n".join(f"{r['label']}: {r['value']}" for r in rows)


def _clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def write_prose(ctx: RunContext, scope_label: str, rows: list[dict[str, str]]) -> dict | None:
    table = figures_text(rows)
    ctx.progress("Writing the report")
    answer = ctx.call_model(
        task="qa_status_report",
        prompt=prompts.build_status_report_prompt(scope_label, table),
        contract=prompts.StatusReportOut,
        schema=prompts.STATUS_REPORT_SCHEMA,
        max_tokens=max_tokens_for("qa_status_report"),
    )
    summary = _clean(answer.summary, _PROSE_LIMITS["summary"])
    risks = [_clean(r, _PROSE_LIMITS["item"]) for r in answer.risks if r.strip()][:3]
    actions = [_clean(r, _PROSE_LIMITS["item"]) for r in answer.actions if r.strip()][:3]
    report = {"summary": summary, "risks": risks, "actions": actions}
    prose = " ".join([summary, *risks, *actions])
    # Numbers in the scope (a release named "R4.2") are not invented either.
    if _numbers(prose) - _numbers(table) - _numbers(scope_label):
        ctx.warnings.append(
            "The AI report mentioned numbers that are not in the figures, so only the figures "
            "are shown."
        )
        return None
    return report if summary else None


def qa_status_report(ctx: RunContext) -> tuple[str, dict[str, Any]]:
    project_id = ctx.execution.target_id
    assert project_id is not None
    raw_release = ctx.execution.input.get("release_id")
    release_id = UUID(str(raw_release)) if raw_release else None
    ctx.progress("Collecting the figures")
    scope, rows = ctx.use_tool("read_status_figures", project_id=project_id, release_id=release_id)
    label = f"project {scope['project_name']}"
    if scope["release_name"]:
        label += f", release {scope['release_name']}"
    result: dict[str, Any] = {
        "scope": scope,
        "figures": rows,
        "generated_at": datetime.now(UTC).isoformat(),
        "report": None,
    }
    ctx.partial = dict(result)
    result["report"] = write_prose(ctx, label, rows)

    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action="ai.status_report_written",
        entity_type="project",
        entity_id=project_id,
        metadata={
            "execution_id": str(ctx.execution.id),
            "release_id": scope["release_id"],
            "schedule_id": ctx.execution.input.get("schedule_id"),
            "prose_kept": result["report"] is not None,
        },
    )
    ctx.commit()
    return ("completed_with_warnings" if ctx.warnings else "completed"), {
        **result,
        **ctx.token_fields(),
    }
