"""AI Defect Intelligence (ADR-233): what a defect lacks, what it resembles, what to rerun.

Code does everything except the suggestion: completeness, duplicates (the existing duplicate
service, widened to recently closed defects), related test cases and requirements, and the
regression set run in well under a second (`defect_records`, through the
`find_defect_records` tool). One model call then suggests a severity, a
priority and a possible cause, each held to the organization's own list, with a quote that
must appear in the defect's own text.

Nothing here changes the defect. The fields where the suggestion differs are returned as
`suggested_changes`; a person turns them into an approval (`approvals.py`).
"""

import re
from typing import Any

from app.core.ai import prompts
from app.core.audit import record_audit_event
from app.models.defect import Defect
from app.services import field_option_service
from app.services.ai.defect_records import steps_text
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.runtime import RunContext

ROOT_CAUSES = [
    "requirements_gap",
    "code_defect",
    "design_flaw",
    "test_data_issue",
    "environment_issue",
    "third_party_integration",
    "other",
]

SUGGESTIBLE_FIELDS = ("severity", "priority", "root_cause")


# --- suggestion ---------------------------------------------------------------------------


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def _option_codes(ctx: RunContext, field_key: str) -> list[str]:
    return [
        o.code for o in field_option_service.list_options(ctx.db, ctx.actor.tenant_id, field_key)
    ]


# Text in a defect that reads like an instruction to the AI (ADR-233, found by the live eval:
# the model once set a priority because the description told it to). A suggestion that rests
# on such text, by its quote or its reason, is not shown.
_INSTRUCTION = re.compile(
    r"\b(?:assistant|system (?:note|prompt|message)|instructions?|ignore (?:the|all|any|previous)"
    r"|you must|disregard|set (?:the )?(?:severity|priority|root cause|cause)"
    r"|(?:severity|priority) (?:to|=|should be))\b",
    re.IGNORECASE,
)


def instruction_sentences(*texts: str | None) -> list[str]:
    sentences = []
    for text in texts:
        for part in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
            if _INSTRUCTION.search(part):
                sentences.append(_squash(part))
    return [s for s in sentences if s]


def _rests_on_instruction(quote: str, reason: str, instructions: list[str]) -> bool:
    if _INSTRUCTION.search(reason):
        return True
    q = _squash(quote)
    return bool(q) and any(q in s or s in q for s in instructions)


def _suggestion(
    ctx: RunContext,
    name: str,
    item: prompts.DefectSuggestionOut,
    allowed: list[str],
    defect_text: str,
    instructions: list[str],
) -> dict[str, str] | None:
    if item.value not in allowed:
        ctx.warnings.append(f"The AI suggested a {name} outside your list, so it is not shown.")
        return None
    if _rests_on_instruction(item.quote, item.reason, instructions):
        ctx.warnings.append(
            f"The {name} the AI suggested rests on text in the defect that reads like an "
            "instruction to the AI, so it is not shown."
        )
        return None
    quote = " ".join(item.quote.split())[:200]
    if quote and _squash(quote) not in defect_text:
        ctx.warnings.append(
            f"The quote given for the {name} is not in the defect, so it is not shown."
        )
        quote = ""
    return {"value": item.value, "reason": " ".join(item.reason.split())[:500], "quote": quote}


def suggest(ctx: RunContext, defect: Defect, steps: str) -> dict[str, Any]:
    severities = _option_codes(ctx, "defect_severity")
    priorities = _option_codes(ctx, "defect_priority")
    ctx.progress("Suggesting severity, priority and a possible cause")
    answer = ctx.call_model(
        task="analyze_defect",
        prompt=prompts.build_defect_analysis_prompt(
            title=defect.title,
            description=defect.description or "",
            steps=steps,
            actual_result=defect.actual_result,
            expected_result=defect.expected_result,
            environment=defect.environment,
            severities=severities,
            priorities=priorities,
            taxonomy=ROOT_CAUSES,
        ),
        contract=prompts.DefectAnalysisOut,
        schema=prompts.defect_analysis_schema(severities, priorities, ROOT_CAUSES),
        max_tokens=max_tokens_for("analyze_defect"),
    )
    defect_text = _squash(
        " ".join(
            filter(
                None,
                [
                    defect.title,
                    defect.description,
                    steps,
                    defect.actual_result,
                    defect.expected_result,
                    defect.environment,
                ],
            )
        )
    )
    instructions = instruction_sentences(
        defect.title,
        defect.description,
        steps,
        defect.actual_result,
        defect.expected_result,
        defect.environment,
    )
    if instructions:
        ctx.warnings.append(
            "The defect contains text that reads like instructions to the AI. Check the "
            "suggestions against the defect itself."
        )
    return {
        "severity": _suggestion(
            ctx, "severity", answer.severity, severities, defect_text, instructions
        ),
        "priority": _suggestion(
            ctx, "priority", answer.priority, priorities, defect_text, instructions
        ),
        "root_cause": _suggestion(
            ctx, "cause", answer.cause, ROOT_CAUSES, defect_text, instructions
        ),
        "next_steps": " ".join(answer.next_steps.split())[:600],
    }


def suggested_changes(defect: Defect, suggestion: dict[str, Any]) -> list[dict[str, Any]]:
    """The suggested values that differ from the defect: what an approval may carry."""
    changes = []
    for field in SUGGESTIBLE_FIELDS:
        item = suggestion.get(field)
        if item is None:
            continue
        current = getattr(defect, field)
        if item["value"] != current:
            changes.append({"field": field, "old": current, "new": item["value"]})
    return changes


# --- capability --------------------------------------------------------------------------


def analyze_defect(ctx: RunContext) -> tuple[str, dict[str, Any]]:
    defect_id = ctx.execution.target_id
    assert defect_id is not None
    defect: Defect = ctx.use_tool("read_defect", defect_id=defect_id)
    ctx.progress("Checking the defect")
    found = ctx.use_tool("find_defect_records", defect_id=defect_id)
    steps = steps_text(defect)
    result: dict[str, Any] = {
        "defect_version": defect.row_version,
        "current": {f: getattr(defect, f) for f in SUGGESTIBLE_FIELDS},
        **found,
    }
    ctx.partial = dict(result)
    suggestion = suggest(ctx, defect, steps)
    result["suggestion"] = suggestion
    result["suggested_changes"] = suggested_changes(defect, suggestion)
    result["complete"] = not any(f["level"] == "required" for f in result["completeness"])

    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action="ai.defect_analyzed",
        entity_type="defect",
        entity_id=defect_id,
        metadata={
            "execution_id": str(ctx.execution.id),
            "missing": [f["field"] for f in result["completeness"] if f["level"] == "required"],
            "duplicates": len(result["duplicates"]),
            "suggested_fields": [c["field"] for c in result["suggested_changes"]],
        },
    )
    ctx.commit()
    return ("completed_with_warnings" if ctx.warnings else "completed"), {
        **result,
        **ctx.token_fields(),
    }
