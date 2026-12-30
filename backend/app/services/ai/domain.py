"""Motor Insurance Domain Expert (ADR-231): checks against approved rules, and answers.

The model only compares and explains. Which rules are relevant is decided by code
(`rules.find_rules`), and "no approved rule covers this" is decided by code too, without a
model call: the agent never fills a gap from its own insurance knowledge. A finding the
model ties to a rule or passage it was not given is dropped.
"""

from typing import Any

from app.core.ai import prompts
from app.core.audit import record_audit_event
from app.services.ai import knowledge
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.rules import RuleMatch
from app.services.ai.runtime import Consulted, RunContext

# Knowledge passages per check: enough to cite, small enough for the 4,096-token context.
_PASSAGES = 3
_EXCLUDED_DOC_TYPES = ["brd"]  # a BRD is what is being checked, not a source of rules


def _rules_text(found: list[RuleMatch]) -> str:
    blocks = []
    for i, rule in enumerate(found, start=1):
        applies = f"\nApplies when: {rule.applies_when}" if rule.applies_when else ""
        blocks.append(
            f'<rule ref="{i}">\n{rule.name} ({rule.rule_key}, version {rule.version}){applies}\n'
            f"Requires: {rule.requires}\n"
            f"If not met ({rule.outcome_on_fail}): {rule.message}\n</rule>"
        )
    return "\n".join(blocks)


def _rule_ref(rule: RuleMatch) -> dict[str, Any]:
    return {
        "key": rule.rule_key,
        "name": rule.name,
        "version": rule.version,
        "citation": rule.citation.model_dump(mode="json") if rule.citation else None,
    }


def check(
    ctx: RunContext,
    *,
    title: str,
    description: str,
    topics: list[str],
    project_id: Any,
    consult: Consulted | None = None,
) -> list[dict[str, Any]]:
    """Findings for one requirement: each {kind, message, rule, passage, by}."""
    text = " ".join([title, description, *topics]).strip()
    found: list[RuleMatch] = ctx.use_tool("find_rules", text=text)
    if not found:
        named = ", ".join(topics) if topics else title
        return [
            {
                "kind": "not_covered",
                "message": f"No approved insurance rule covers: {named}.",
                "rule": None,
                "passage": None,
                "by": "rules",
            }
        ]
    hits = ctx.use_tool(
        "search_knowledge",
        question=text[:1000],
        project_id=project_id,
        exclude_doc_types=_EXCLUDED_DOC_TYPES,
        limit=_PASSAGES,
    )
    answer = ctx.call_model(
        task="domain_check",
        prompt=prompts.build_domain_check_prompt(
            title, description, _rules_text(found), knowledge.format_excerpts(hits)
        ),
        contract=prompts.DomainCheckOut,
        schema=prompts.DOMAIN_CHECK_SCHEMA,
        max_tokens=max_tokens_for("domain_check"),
        consult=consult,
    )
    findings: list[dict[str, Any]] = []
    dropped = 0
    for item in answer.items:
        rule = found[item.rule - 1] if 1 <= item.rule <= len(found) else None
        if item.rule and rule is None:
            dropped += 1  # a rule the model was not given: never trust it
            continue
        if item.kind in ("consistent", "conflict") and rule is None:
            dropped += 1  # agreement or conflict with nothing named means nothing
            continue
        hit = hits[item.passage - 1] if 1 <= item.passage <= len(hits) else None
        findings.append(
            {
                "kind": item.kind,
                "message": item.message.strip()[:1000],
                "rule": _rule_ref(rule) if rule else None,
                "passage": hit.citation.model_dump(mode="json") if hit else None,
                "by": "model",
            }
        )
    if dropped:
        ctx.warnings.append(
            f"Dropped {dropped} finding(s) for '{title[:80]}' that named a rule it was not given."
        )
    if not findings:
        findings.append(
            {
                "kind": "unclear",
                "message": "Related approved rules exist, but the check found nothing to report. "
                "Compare them by hand: " + ", ".join(r.rule_key for r in found) + ".",
                "rule": None,
                "passage": None,
                "by": "model",
            }
        )
    return findings


def summarise(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["kind"]] = counts.get(f["kind"], 0) + 1
    return counts


# --- capabilities ------------------------------------------------------------------------


def _audit(ctx: RunContext, action: str, entity_type: str, entity_id: Any, **meta: Any) -> None:
    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata={**meta, "execution_id": str(ctx.execution.id)},
    )
    ctx.commit()


def check_requirement(ctx: RunContext) -> tuple[str, dict]:
    requirement_id = ctx.execution.target_id
    assert requirement_id is not None
    requirement, out = ctx.use_tool("read_requirement", requirement_id=requirement_id)
    ctx.progress("Comparing with the approved insurance rules")
    criteria = getattr(out, "acceptance_criteria", None) or []
    description = "\n".join([out.description or "", *[str(c) for c in criteria]]).strip()
    findings = check(
        ctx,
        title=requirement.title,
        description=description,
        topics=[],
        project_id=requirement.project_id,
    )
    counts = summarise(findings)
    _audit(ctx, "ai.requirement_domain_checked", "requirement", requirement_id, **counts)
    status = "completed_with_warnings" if ctx.warnings else "completed"
    return status, {"findings": findings, "summary": counts, **ctx.token_fields()}


NOT_COVERED_ANSWER = (
    "The approved documents and insurance rules do not cover this. Ask the team that owns "
    "the product rules, or add the document to AI > Knowledge and have it approved."
)


def answer_domain_question(ctx: RunContext) -> tuple[str, dict]:
    question = str(ctx.execution.input["question"])
    project_id = ctx.execution.input.get("project_id")
    hits = ctx.use_tool(
        "search_knowledge",
        question=question,
        project_id=project_id,
        exclude_doc_types=_EXCLUDED_DOC_TYPES,
        limit=5,
    )
    found: list[RuleMatch] = ctx.use_tool("find_rules", text=question, limit=3)
    rules_out = [_rule_ref(r) for r in found]
    if not hits and not found:
        # Nothing approved to answer from: say so, without asking the model.
        _audit(ctx, "ai.domain_question_answered", "user", ctx.actor.user_id, covered=False)
        return "completed", {
            "answer": NOT_COVERED_ANSWER,
            "covered": False,
            "citations": [],
            "rules": [],
            **ctx.token_fields(),
        }
    ctx.progress("Writing the answer")
    answer = ctx.call_model(
        task="answer_domain_question",
        prompt=prompts.build_domain_answer_prompt(
            question, _rules_text(found), knowledge.format_excerpts(hits)
        ),
        contract=prompts.DomainAnswerOut,
        schema=prompts.DOMAIN_ANSWER_SCHEMA,
        max_tokens=max_tokens_for("answer_domain_question"),
    )
    cited = []
    for ref in dict.fromkeys(answer.refs):
        if 1 <= ref <= len(hits):
            cited.append(hits[ref - 1].citation.model_dump(mode="json"))
        else:
            ctx.warnings.append("The answer referred to a passage it was not given; ignored.")
    covered = answer.covered and bool(cited or found)
    _audit(ctx, "ai.domain_question_answered", "user", ctx.actor.user_id, covered=covered)
    status = "completed_with_warnings" if ctx.warnings else "completed"
    return status, {
        "answer": answer.answer.strip()
        if covered
        else (answer.answer.strip() or NOT_COVERED_ANSWER),
        "covered": covered,
        "citations": cited,
        "rules": rules_out,
        **ctx.token_fields(),
    }
