"""The BRD workflow (ADR-231): a business requirements document in, reviewable drafts out.

Stages, in order:

1. **extract**: the BRD's chunks, in batches that fit the model's context; each batch gives
   requirements, created as `draft` requirements with a citation to their page.
2. **domain**: each requirement that states business-rule topics is checked against the
   approved insurance rules by the Motor Insurance Domain Expert (`domain.check`).
3. **test_cases**: draft test cases per requirement, linked to it.

The run works in turns (ADR-231). Before each model call it checks `ctx.turn_over()`; when
the turn is used up (and has done at least one piece of work, so every turn moves the run
forward) it returns `CONTINUE` with its state, which is stored as the run's
result, and the next turn carries on from there. Everything created along the way is a
draft registered for review by the create tools themselves.

A model failure on one batch or requirement is a warning and the run moves on; two in a
row mean the model is not answering, and the run stops (keeping its drafts).
"""

import copy
import re
from typing import Any
from uuid import UUID

from app.core.ai import prompts
from app.core.ai.base import AIProviderError
from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.errors import AppError, ConflictError
from app.models.ai_platform import AIDraftRecord
from app.services.ai import domain, knowledge, registry
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.runtime import CONTINUE, Consulted, RunContext

DOMAIN_AGENT = "motor_domain_expert"
_MAX_CONSECUTIVE_FAILURES = 2
_MAX_CRITERION_CHARS = 2000


# --- batches -----------------------------------------------------------------------------


def batches(chunks: list[Any], max_chars: int) -> list[list[Any]]:
    """Consecutive chunks grouped up to `max_chars` of text (always at least one)."""
    out: list[list[Any]] = []
    current: list[Any] = []
    size = 0
    for chunk in chunks:
        if current and size + len(chunk.text) > max_chars:
            out.append(current)
            current, size = [], 0
        current.append(chunk)
        size += len(chunk.text)
    if current:
        out.append(current)
    return out


def _excerpt(batch: list[Any]) -> tuple[str, list[int]]:
    parts, pages = [], []
    for chunk in batch:
        page = chunk.page or 1
        if page not in pages:
            pages.append(page)
        heading = f" ({chunk.section})" if chunk.section else ""
        parts.append(f"[page {page}]{heading}\n{chunk.text}")
    text = knowledge.neutralize("\n\n".join(parts), "brd_excerpt")
    return text, pages


def ref_in_text(ref: str, text: str) -> bool:
    """Whether the BRD id the model gave is written in the excerpt. A small model numbers
    requirements that have no id (BR-1, BR-2...), so an id is kept only when the document
    has it: case and spacing are ignored, and it must not be part of a longer id."""
    words = [re.escape(w) for w in re.split(r"[\s._-]+", ref.strip()) if w]
    if not words:
        return False
    pattern = r"(?<![\w.-])" + r"[\s._-]*".join(words) + r"(?![\w-]|\.\d)"
    return re.search(pattern, text, re.IGNORECASE) is not None


# --- state -------------------------------------------------------------------------------


def _new_state(ctx: RunContext, source: Any, total_batches: int, chunk_count: int) -> dict:
    data = ctx.execution.input
    return {
        "stage": "extract",
        "source_id": str(source.id),
        "source_title": source.title,
        "source_version": source.version_label,
        "chunk_count": chunk_count,
        "batch": 0,
        "batches_total": total_batches,
        "generate_test_cases": bool(data.get("generate_test_cases", True)),
        "cases_per_requirement": max(1, min(int(data.get("cases_per_requirement", 2)), 3)),
        "requirements": [],
        "refs_seen": [],
        "position": 0,
        "counts": {
            "requirements": 0,
            "test_cases": 0,
            "repeated_refs_skipped": 0,
            "domain_checked": 0,
            "conflicts": 0,
            "not_covered": 0,
            "possible_duplicates": 0,
        },
        "warnings": [],
        "tokens": {"prompt_tokens": 0, "completion_tokens": 0},
        "items": [],
    }


def _refresh_items(state: dict) -> dict:
    """`items`: the per-requirement summary the screens show (and what tells the runner
    there is partial work to keep if the run fails)."""
    state["items"] = [
        {
            "record_id": r["record_id"],
            "requirement_id": r["requirement_id"],
            "title": r["title"],
            "ref": r["ref"],
            "page": r["page"],
            "test_cases": r["test_cases"],
            "findings": r["findings"],
        }
        for r in state["requirements"]
    ]
    return state


def _save(ctx: RunContext, state: dict) -> dict:
    """Folds this turn's warnings and tokens into the state (and resets the turn's)."""
    state["warnings"].extend(ctx.warnings)
    ctx.warnings.clear()
    state["tokens"]["prompt_tokens"] += ctx.prompt_tokens
    state["tokens"]["completion_tokens"] += ctx.completion_tokens
    ctx.prompt_tokens = ctx.completion_tokens = 0
    total = state["tokens"]["prompt_tokens"] + state["tokens"]["completion_tokens"]
    state.update(
        prompt_tokens=state["tokens"]["prompt_tokens"],
        completion_tokens=state["tokens"]["completion_tokens"],
        total_tokens=total,
    )
    return _refresh_items(state)


def _pause(ctx: RunContext, state: dict) -> tuple[str, dict]:
    ctx.partial = None
    return CONTINUE, _save(ctx, state)


class _Failures:
    """Counts consecutive model failures: one is a warning, two stop the run."""

    def __init__(self) -> None:
        self.count = 0

    def failed(self, ctx: RunContext, what: str, exc: AIProviderError) -> None:
        self.count += 1
        if self.count >= _MAX_CONSECUTIVE_FAILURES:
            raise exc
        ctx.warnings.append(f"Skipped {what}: the model did not give a usable answer.")

    def ok(self) -> None:
        self.count = 0


# --- stages ------------------------------------------------------------------------------


def _extract_batch(
    ctx: RunContext, state: dict, batch: list[Any], source: Any, project_id: UUID
) -> None:
    settings = get_settings()
    text, pages = _excerpt(batch)
    answer = ctx.call_model(
        task="extract_requirements",
        prompt=prompts.build_extract_prompt(text, pages),
        contract=prompts.ExtractOut,
        schema=prompts.EXTRACT_SCHEMA,
        max_tokens=max_tokens_for("extract_requirements"),
    )
    by_page: dict[int, Any] = {}
    for chunk in batch:
        by_page.setdefault(chunk.page or 1, chunk)
    corrected = 0
    invented_refs = 0
    for item in answer.items:
        if len(state["requirements"]) >= settings.ai_brd_max_requirements:
            ctx.warnings.append(
                f"Stopped at {settings.ai_brd_max_requirements} requirements "
                "(AI_BRD_MAX_REQUIREMENTS); the rest of the document was not read."
            )
            state["batch"] = state["batches_total"]
            return
        title = " ".join(item.title.split())[:500]
        if len(title) < 5:
            ctx.warnings.append("Skipped a requirement with no usable title.")
            continue
        ref = item.ref.strip()[:100] or None
        if ref and not ref_in_text(ref, text):
            ref = None  # not in the BRD: the model made it up
            invented_refs += 1
        if ref and ref.lower() in state["refs_seen"]:
            state["counts"]["repeated_refs_skipped"] += 1
            continue
        page = item.page
        if page not in by_page:
            page = pages[0]
            corrected += 1
        chunk = by_page[page]
        citation = {
            "source_id": state["source_id"],
            "title": state["source_title"],
            "version_label": state["source_version"],
            "page": page,
            "section": chunk.section,
            "chunk_id": str(chunk.id),
        }
        version = f" {state['source_version']}" if state["source_version"] else ""
        where = f"{state['source_title']}{version}, page {page}" + (f", {ref}" if ref else "")
        description = f"{item.description.strip()}\n\nSource: {where}"
        criteria = [c.strip()[:_MAX_CRITERION_CHARS] for c in item.acceptance_criteria]
        topics = [t.strip()[:200] for t in item.rule_topics if t.strip()][:8]
        try:
            draft = ctx.use_tool(
                "create_requirement_draft",
                project_id=project_id,
                title=title,
                description=description,
                acceptance_criteria=criteria,
                review={
                    "source_ref": ref,
                    "citation": citation,
                    "meta": {"no_ref": ref is None, "rule_topics": topics},
                },
            )
        except AppError as exc:
            ctx.warnings.append(f"Could not save requirement '{title[:80]}': {exc.message}")
            continue
        if ref:
            state["refs_seen"].append(ref.lower())
        if draft.review.duplicates:
            state["counts"]["possible_duplicates"] += 1
        state["requirements"].append(
            {
                "record_id": str(draft.review.id),
                "requirement_id": str(draft.entity_id),
                "title": title,
                "description": item.description.strip()[:3000],
                "criteria": criteria[:10],
                "topics": topics,
                "ref": ref,
                "page": page,
                "citation": citation,
                "findings": None,
                "test_cases": 0,
            }
        )
        state["counts"]["requirements"] += 1
    if invented_refs:
        ctx.warnings.append(
            f"Removed an ID the BRD does not contain from {invented_refs} requirement(s); "
            "they are marked as having no ID in the BRD."
        )
    if corrected:
        ctx.warnings.append(
            f"Corrected the page of {corrected} requirement(s) to the first page of their part."
        )
    state["batch"] += 1


def _set_findings(ctx: RunContext, record_id: str, findings: list[dict]) -> None:
    ctx.tenant_context()
    record = ctx.db.get(AIDraftRecord, UUID(record_id))
    if record is not None:
        record.findings = findings
        ctx.commit()


def _consulted_domain_expert(ctx: RunContext) -> Consulted | None:
    version, definition, enabled = registry.resolve_version(
        ctx.db, ctx.actor.tenant_id, DOMAIN_AGENT
    )
    ctx.tenant_context()
    if not enabled:
        return None
    return Consulted(definition, version.label)


# --- handler -----------------------------------------------------------------------------


def brd_to_drafts(ctx: RunContext) -> tuple[str, dict]:
    settings = get_settings()
    project_id = ctx.execution.project_id
    assert project_id is not None
    source_id = UUID(str(ctx.execution.input["knowledge_source_id"]))
    source, chunks = ctx.use_tool("read_knowledge_source", source_id=source_id)
    if source.doc_type != "brd":
        raise ConflictError("Only a document of type BRD can be turned into drafts")
    if source.project_id is not None and source.project_id != project_id:
        raise ConflictError("This BRD belongs to another project")
    if not chunks:
        raise ConflictError("This document has no extracted text")
    groups = batches(chunks, settings.ai_brd_batch_chars)

    previous = ctx.execution.result or {}
    if previous.get("stage"):
        # A copy: the stored dict must not be changed in place, or the new state would be
        # the same object and the ORM would not see a change to save.
        state = copy.deepcopy(previous)
        if state["chunk_count"] != len(chunks):
            raise ConflictError("The BRD was extracted again during the run; start a new run")
    else:
        state = _new_state(ctx, source, len(groups), len(chunks))
    ctx.partial = _refresh_items(state)
    failures = _Failures()
    done_this_turn = 0  # a turn always does at least one piece of work

    # 1. extract
    while state["stage"] == "extract":
        if state["batch"] >= len(groups):
            state["stage"] = "domain"
            state["position"] = 0
            break
        if done_this_turn and ctx.turn_over():
            return _pause(ctx, state)
        ctx.progress(f"Reading the BRD: part {state['batch'] + 1} of {len(groups)}")
        try:
            _extract_batch(ctx, state, groups[state["batch"]], source, project_id)
            failures.ok()
        except AIProviderError as exc:
            failures.failed(ctx, f"part {state['batch'] + 1} of the BRD", exc)
            state["batch"] += 1
        done_this_turn += 1
        ctx.partial = _refresh_items(state)

    # 2. domain check
    if state["stage"] == "domain":
        to_check = [r for r in state["requirements"] if r["topics"]]
        consult = None
        if to_check and "ai.rules.view" not in ctx.actor.permissions:
            ctx.warnings.append("Skipped the insurance rule check: you cannot view rules.")
            to_check = []
        elif to_check:
            consult = _consulted_domain_expert(ctx)
            if consult is None:
                ctx.warnings.append(
                    "Skipped the insurance rule check: the Motor Insurance Domain Expert is "
                    "switched off for your organization."
                )
                to_check = []
        while state["position"] < len(to_check):
            req = to_check[state["position"]]
            if done_this_turn and ctx.turn_over():
                return _pause(ctx, state)
            ctx.progress(
                f"Checking against insurance rules: requirement {state['position'] + 1} "
                f"of {len(to_check)}"
            )
            try:
                findings = domain.check(
                    ctx,
                    title=req["title"],
                    description=req["description"],
                    topics=req["topics"],
                    project_id=project_id,
                    consult=consult,
                )
                failures.ok()
            except AIProviderError as exc:
                failures.failed(ctx, f"the rule check of '{req['title'][:80]}'", exc)
                findings = None
            if findings is not None:
                req["findings"] = domain.summarise(findings)
                state["counts"]["domain_checked"] += 1
                state["counts"]["conflicts"] += req["findings"].get("conflict", 0)
                state["counts"]["not_covered"] += req["findings"].get("not_covered", 0)
                _set_findings(ctx, req["record_id"], findings)
            state["position"] += 1
            done_this_turn += 1
            ctx.partial = _refresh_items(state)
        state["stage"] = "test_cases"
        state["position"] = 0

    # 3. test cases
    if state["stage"] == "test_cases":
        wanted = state["generate_test_cases"]
        if wanted and "testcase.create" not in ctx.actor.permissions:
            ctx.warnings.append("Skipped test cases: you cannot create test cases.")
            wanted = False
        requirements = state["requirements"] if wanted else []
        while state["position"] < len(requirements):
            req = requirements[state["position"]]
            if done_this_turn and ctx.turn_over():
                return _pause(ctx, state)
            ctx.progress(
                f"Writing test cases: requirement {state['position'] + 1} of {len(requirements)}"
            )
            try:
                _write_cases(ctx, state, req, project_id)
                failures.ok()
            except AIProviderError as exc:
                failures.failed(ctx, f"test cases for '{req['title'][:80]}'", exc)
            state["position"] += 1
            done_this_turn += 1
            ctx.partial = _refresh_items(state)
        state["stage"] = "done"

    _save(ctx, state)
    ctx.partial = None
    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action="ai.brd_drafts_created",
        entity_type="project",
        entity_id=project_id,
        metadata={
            "execution_id": str(ctx.execution.id),
            "knowledge_source_id": state["source_id"],
            **state["counts"],
        },
    )
    ctx.commit()
    status = "completed_with_warnings" if state["warnings"] else "completed"
    if not state["requirements"]:
        state["warnings"].append("No requirements were found in this document.")
        status = "completed_with_warnings"
    return status, state


def _write_cases(ctx: RunContext, state: dict, req: dict, project_id: UUID) -> None:
    findings = _findings_of(ctx, req["record_id"])
    notes = [
        f"{f['kind'].replace('_', ' ')}: {f['message']}"
        for f in findings
        if f["kind"] in ("conflict", "consistent", "not_covered")
    ][:5]
    answer = ctx.call_model(
        task="generate_test_cases",
        prompt=prompts.build_generate_prompt(
            req["title"],
            req["description"],
            state["cases_per_requirement"],
            acceptance_criteria=req["criteria"],
            domain_notes=notes,
        ),
        contract=prompts.GenerateOut,
        schema=prompts.GENERATE_SCHEMA,
        max_tokens=max_tokens_for("generate_test_cases"),
    )
    for suggestion in answer.items[: state["cases_per_requirement"]]:
        title = " ".join(suggestion.title.split())[:500]
        steps = [(s.action, s.expected) for s in suggestion.steps if s.action.strip()]
        if len(title) < 5 or not steps:
            ctx.warnings.append(f"Skipped a test case for '{req['title'][:80]}' with no steps.")
            continue
        try:
            draft = ctx.use_tool(
                "create_test_case_draft",
                project_id=project_id,
                title=title,
                description=suggestion.description,
                steps=steps,
                preconditions=suggestion.preconditions,
                test_data=suggestion.test_data,
                expected_result=suggestion.expected_result,
                requirement_ref=req["ref"],
                scenario_type=suggestion.scenario_type,
                review={
                    "parent_id": UUID(req["record_id"]),
                    "source_ref": req["ref"],
                    "citation": req["citation"],
                },
            )
            ctx.use_tool(
                "link_test_case",
                requirement_id=UUID(req["requirement_id"]),
                test_case_id=draft.entity_id,
            )
        except AppError as exc:
            ctx.warnings.append(
                f"Could not save a test case for '{req['title'][:80]}': {exc.message}"
            )
            continue
        if draft.warning and draft.warning not in ctx.warnings:
            ctx.warnings.append(draft.warning)
        if draft.review.duplicates:
            state["counts"]["possible_duplicates"] += 1
        req["test_cases"] += 1
        state["counts"]["test_cases"] += 1


def _findings_of(ctx: RunContext, record_id: str) -> list[dict]:
    ctx.tenant_context()
    record = ctx.db.get(AIDraftRecord, UUID(record_id))
    return list(record.findings or []) if record is not None else []
