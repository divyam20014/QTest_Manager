"""Agent tools (ADR-229).

A tool is a typed wrapper around an existing service call. Agents never query or
write tables themselves: they go through a tool, which calls the same service the
screens use, with the initiating user's role and permissions, so every access rule
(project membership, tester visibility, archived projects) applies unchanged.

Levels (plan section 4): L0 reads; L1 creates a draft or a suggestion-like record a
person reviews. There are no L2 or L3 tools yet, so no agent can change or delete an
existing record. `ALLOWED_LEVELS` enforces that.

ADR-231: every record an L1 tool creates is registered in `ai_draft_records` by the tool
itself, with its possible duplicates, so no capability can create a draft that skips the
Reviews tab.

`run(ctx, **kwargs)` returns the value for the handler and a short, non-sensitive
`detail` for the step record (ids and counts, never record text).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import ValidationAppError
from app.models.defect import Defect
from app.models.requirement import Requirement
from app.models.test_case import TestCase
from app.schemas.requirement import RequirementCreateRequest
from app.schemas.test_case import StepIn, TestCaseCreateRequest
from app.services import (
    custom_field_service,
    defect_service,
    project_service,
    requirement_service,
    test_case_service,
    tester_visibility,
)
from app.services.ai import (
    defect_records,
    drafts,
    insurance_fields,
    knowledge,
    premium,
    premium_plans,
    rules,
    status_figures,
)
from app.services.ai.caller import Caller
from app.services.ai.keywords import extract_keywords


class _Actor(Protocol):
    @property
    def tenant_id(self) -> UUID: ...
    @property
    def user_id(self) -> UUID: ...
    @property
    def role_code(self) -> str: ...
    @property
    def permissions(self) -> set[str]: ...


class _Execution(Protocol):
    @property
    def id(self) -> UUID: ...


class RunContext(Protocol):
    """What a tool may use from `runtime.RunContext`: the session, the actor and the run
    (whose id the drafts are registered under). A Protocol, so this module does not import
    the runtime (which imports this one)."""

    @property
    def db(self) -> Session: ...
    @property
    def actor(self) -> _Actor: ...
    @property
    def execution(self) -> _Execution: ...


ALLOWED_LEVELS = ("L0", "L1")


@dataclass(frozen=True)
class Tool:
    name: str
    level: str
    description: str
    permissions: tuple[str, ...]
    run: Callable[..., tuple[Any, dict]]


def _who(ctx: "RunContext") -> tuple:
    a = ctx.actor
    return a.tenant_id, a.role_code, a.user_id


# --- L0: read ----------------------------------------------------------------------------


def _read_requirement(ctx: "RunContext", *, requirement_id: UUID) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    requirement = requirement_service.get_requirement(
        ctx.db, tenant_id, role_code, user_id, requirement_id
    )
    out = requirement_service.to_out(ctx.db, requirement)
    return (requirement, out), {"requirement_id": str(requirement_id)}


def _read_requirement_versions(ctx: "RunContext", *, requirement_id: UUID) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    versions = requirement_service.list_versions(
        ctx.db, tenant_id, role_code, user_id, requirement_id
    )
    return versions, {"requirement_id": str(requirement_id), "versions": len(versions)}


def _read_linked_test_cases(ctx: "RunContext", *, requirement_id: UUID) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    requirement = requirement_service.get_requirement(
        ctx.db, tenant_id, role_code, user_id, requirement_id
    )
    linked = requirement_service.to_detail_out(ctx.db, requirement).linked_test_cases
    return linked, {"requirement_id": str(requirement_id), "linked": len(linked)}


def _read_test_case(ctx: "RunContext", *, test_case_id: UUID) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    case = test_case_service.get_test_case(ctx.db, tenant_id, role_code, user_id, test_case_id)
    return test_case_service.to_out(ctx.db, case), {"test_case_id": str(test_case_id)}


def _read_defect(ctx: "RunContext", *, defect_id: UUID) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    defect = defect_service.get_defect(ctx.db, tenant_id, role_code, user_id, defect_id)
    return defect, {"defect_id": str(defect_id)}


def _find_defect_records(ctx: "RunContext", *, defect_id: UUID) -> tuple[Any, dict]:
    """ADR-233: the defect's duplicates, related test cases and requirements, regression set
    and completeness, computed by code as the initiating user."""
    tenant_id, role_code, user_id = _who(ctx)
    defect = defect_service.get_defect(ctx.db, tenant_id, role_code, user_id, defect_id)
    found = defect_records.find(ctx.db, ctx.actor, defect)
    return found, {
        "defect_id": str(defect_id),
        "duplicates": len(found["duplicates"]),
        "related": sum(len(v) for v in found["related"].values()),
        "regression_set": len(found["regression_set"]),
    }


def _read_status_figures(
    ctx: "RunContext", *, project_id: UUID, release_id: UUID | None = None
) -> tuple[Any, dict]:
    """ADR-233: a project's (or release's) figures from the report services."""
    scope, rows = status_figures.compute(ctx.db, ctx.actor, project_id, release_id)
    return (scope, rows), {"project_id": str(project_id), "figures": len(rows)}


# The assistant's retrieval (ADR-060): keyword matching over the projects the user can
# see, never a table scan of the tenant. Phase 2 adds document retrieval.
_MAX_CONTEXT_CHARS = 4000
_MAX_PROJECTS_SCANNED = 10
_MAX_ITEMS_PER_KIND = 10


def _search_tenant_data(ctx: "RunContext", *, question: str) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    db = ctx.db
    projects, _ = project_service.list_projects(
        db, tenant_id, role_code, user_id, page=1, page_size=_MAX_PROJECTS_SCANNED
    )
    project_ids = [p.id for p in projects]
    project_names = {p.id: p.name for p in projects}
    if not project_ids:
        return "", {"projects": 0, "lines": 0}

    keywords = extract_keywords(question)
    lines: list[str] = []

    if "coverage" in question.lower():
        for project in projects[:_MAX_PROJECTS_SCANNED]:
            report = requirement_service.get_coverage_report(
                db, tenant_id, role_code, user_id, project.id
            )
            lines.append(
                f"Project '{project.name}': requirement coverage "
                f"{report.covered_requirements}/{report.total_requirements} "
                f"({report.coverage_percentage:.0f}%)"
            )

    if keywords:
        case_query = (
            select(TestCase)
            .where(TestCase.tenant_id == tenant_id, TestCase.project_id.in_(project_ids))
            .where(or_(*[TestCase.title.ilike(f"%{kw}%") for kw in keywords]))
            .limit(_MAX_ITEMS_PER_KIND)
        )
        # ADR-093: never reveal cases a scoped Tester cannot see.
        case_query = tester_visibility.scope_case_query(
            db, tenant_id, role_code, user_id, case_query
        )
        for c in db.execute(case_query).scalars():
            lines.append(
                f"Test case '{c.title}' (project '{project_names.get(c.own_project_id, '?')}'): "
                f"status={c.status}, priority={c.priority}"
            )
        for r in db.execute(
            select(Requirement)
            .where(Requirement.tenant_id == tenant_id, Requirement.project_id.in_(project_ids))
            .where(or_(*[Requirement.title.ilike(f"%{kw}%") for kw in keywords]))
            .limit(_MAX_ITEMS_PER_KIND)
        ).scalars():
            lines.append(
                f"Requirement '{r.title}' (project '{project_names.get(r.project_id, '?')}')"
            )
        for d in db.execute(
            select(Defect)
            .where(Defect.tenant_id == tenant_id, Defect.project_id.in_(project_ids))
            .where(or_(*[Defect.title.ilike(f"%{kw}%") for kw in keywords]))
            .limit(_MAX_ITEMS_PER_KIND)
        ).scalars():
            lines.append(
                f"Defect '{d.title}' (project '{project_names.get(d.project_id, '?')}'): "
                f"status={d.status}, severity={d.severity}"
            )

    context = "\n".join(lines)[:_MAX_CONTEXT_CHARS]
    return context, {"projects": len(project_ids), "keywords": len(keywords), "lines": len(lines)}


# ADR-230: the organization's approved documents and rules. Both run as the initiating
# user: a Tester's search never returns another project's documents.


def _caller(ctx: "RunContext") -> Caller:
    a = ctx.actor
    return Caller(a.tenant_id, a.user_id, a.role_code, frozenset(a.permissions))


def _search_knowledge(
    ctx: "RunContext",
    *,
    question: str,
    project_id: UUID | None = None,
    doc_types: list[str] | None = None,
    exclude_doc_types: list[str] | None = None,
    limit: int = 6,
) -> tuple[Any, dict]:
    hits = knowledge.search(
        ctx.db,
        _caller(ctx),
        question,
        project_id=project_id,
        doc_types=doc_types,
        exclude_doc_types=exclude_doc_types,
        limit=limit,
    )
    return hits, {
        "hits": len(hits),
        "citations": [
            {
                "source_id": str(h.citation.source_id),
                "chunk_id": str(h.citation.chunk_id),
                "page": h.citation.page,
            }
            for h in hits
        ],
    }


def _evaluate_rules(
    ctx: "RunContext",
    *,
    facts: dict,
    as_of: date | None = None,
    rule_keys: list[str] | None = None,
    category: str | None = None,
) -> tuple[Any, dict]:
    result = rules.evaluate(
        ctx.db, _caller(ctx), facts, as_of=as_of, rule_keys=rule_keys, category=category
    )
    return result, {
        "as_of": result.as_of.isoformat(),
        "rules": [
            {"key": r.rule_key, "version": r.version, "result": r.result} for r in result.results
        ],
    }


def _read_knowledge_source(ctx: "RunContext", *, source_id: UUID) -> tuple[Any, dict]:
    source, chunks = knowledge.read_for_agent(ctx.db, _caller(ctx), source_id)
    return (source, chunks), {"source_id": str(source_id), "chunks": len(chunks)}


def _find_rules(
    ctx: "RunContext", *, text: str, as_of: date | None = None, limit: int = 5
) -> tuple[Any, dict]:
    found = rules.find_rules(ctx.db, _caller(ctx), text, as_of=as_of, limit=limit)
    return found, {"rules": [{"key": r.rule_key, "version": r.version} for r in found]}


def _find_premium_plan(
    ctx: "RunContext", *, plan_key: str | None, as_of: date, facts: dict
) -> tuple[Any, dict]:
    chosen = premium_plans.choose(ctx.db, _caller(ctx), plan_key=plan_key, as_of=as_of, facts=facts)
    return chosen, {"plan": chosen.plan.key, "version": chosen.version.version}


def _calculate_premium(ctx: "RunContext", *, definition: dict, facts: dict) -> tuple[Any, dict]:
    calc = premium.calculate(definition, facts)
    return calc, {
        "status": calc.status,
        "steps": len(calc.steps),
        "missing_inputs": calc.missing_inputs,
    }


@dataclass
class DocumentFields:
    """A document read for validation: its own lines page by page and every label found.
    Values never go into the step record (personal data, G11): only counts do."""

    source_id: UUID
    title: str
    file_name: str
    doc_type: str
    text: insurance_fields.DocumentText
    found: dict[str, list[insurance_fields.Found]]


def _read_document_fields(ctx: "RunContext", *, source_id: UUID) -> tuple[Any, dict]:
    caller = _caller(ctx)
    source = knowledge.get_source_row(ctx.db, caller, source_id)
    contents, file_name, _ = knowledge.get_file(ctx.db, caller, source_id)
    settings = get_settings()
    text = insurance_fields.read_lines(
        file_name,
        contents,
        max_pages=settings.ai_knowledge_max_pages,
        max_unzipped=settings.ai_knowledge_docx_max_unzipped_bytes,
    )
    found = insurance_fields.extract(text)
    doc = DocumentFields(source.id, source.title, file_name, source.doc_type, text, found)
    return doc, {
        "source_id": str(source_id),
        "pages": text.page_count,
        "unreadable_pages": len(text.unreadable_pages),
        "fields_found": len(found),
    }


# --- L1: drafts ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Draft:
    """What an L1 create tool returns: the new record's id and title, its review record,
    and any warning (for example a Scenario type the organization's field does not offer)."""

    entity_id: UUID
    title: str
    review: Any
    warning: str | None = None


def _register(
    ctx: "RunContext",
    *,
    project_id: UUID,
    entity_type: str,
    entity_id: UUID,
    title: str,
    similar_text: str,
    review: dict | None,
) -> Any:
    """Registers a just-created draft for review, with its possible duplicates."""
    review = review or {}
    set_tenant_context(ctx.db, str(ctx.actor.tenant_id))  # the create committed
    duplicates = drafts.similar(
        ctx.db,
        project_id=project_id,
        entity_type=entity_type,
        title=title,
        text=similar_text,
        exclude_ids={entity_id},
    )
    record = drafts.register(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        project_id=project_id,
        execution_id=ctx.execution.id,
        entity_type=entity_type,
        entity_id=entity_id,
        title=title,
        parent_id=review.get("parent_id"),
        source_ref=review.get("source_ref"),
        citation=review.get("citation"),
        findings=review.get("findings"),
        duplicates=duplicates or None,
        meta=review.get("meta"),
    )
    ctx.db.commit()
    set_tenant_context(ctx.db, str(ctx.actor.tenant_id))
    return record


def _create_requirement_draft(
    ctx: "RunContext",
    *,
    project_id: UUID,
    title: str,
    description: str,
    acceptance_criteria: list[str] | None = None,
    review: dict | None = None,
) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    requirement = requirement_service.create_requirement(
        ctx.db,
        tenant_id,
        role_code,
        user_id,
        project_id,
        RequirementCreateRequest(
            title=title,
            description=description,
            status="draft",
            acceptance_criteria=[c for c in (acceptance_criteria or []) if c.strip()][:20],
        ),
    )
    requirement_id = requirement.id
    record = _register(
        ctx,
        project_id=project_id,
        entity_type="requirement",
        entity_id=requirement_id,
        title=title,
        similar_text=f"{title} {description.split(chr(10) + chr(10) + 'Source: ')[0]}",
        review=review,
    )
    return Draft(requirement_id, title, record), {
        "requirement_id": str(requirement_id),
        "draft_record_id": str(record.id),
        "duplicates": len(record.duplicates or []),
    }


def _create_test_case_draft(
    ctx: "RunContext",
    *,
    project_id: UUID,
    title: str,
    description: str,
    steps: list[tuple[str, str]],
    preconditions: str | None = None,
    test_data: str | None = None,
    expected_result: str | None = None,
    requirement_ref: str | None = None,
    scenario_type: str | None = None,
    review: dict | None = None,
) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    case = test_case_service.create_test_case(
        ctx.db,
        tenant_id,
        role_code,
        user_id,
        project_id,
        TestCaseCreateRequest(
            title=title,
            description=description,
            priority="Medium",
            steps=[StepIn(action=a, expected=e) for a, e in steps],
            preconditions=preconditions or None,
            test_data=test_data or None,
            expected_result=expected_result or None,
            requirement_ref=(requirement_ref or None) and requirement_ref[:100],
        ),
    )
    case_id, case_status = case.id, case.status
    warning = None
    if scenario_type:
        set_tenant_context(ctx.db, str(tenant_id))
        try:
            custom_field_service.set_values_for_owner(
                ctx.db,
                tenant_id,
                role_code,
                user_id,
                "test_case",
                case_id,
                {custom_field_service.SCENARIO_TYPE_KEY: scenario_type},
            )
        except ValidationAppError:
            # The organization removed the field or changed its options: leave it empty.
            ctx.db.rollback()
            warning = "The Scenario type field is missing or does not offer this value."
    record = _register(
        ctx,
        project_id=project_id,
        entity_type="test_case",
        entity_id=case_id,
        title=title,
        similar_text=f"{title} {description}",
        review=review,
    )
    return Draft(case_id, title, record, warning), {
        "test_case_id": str(case_id),
        "status": case_status,
        "draft_record_id": str(record.id),
        "duplicates": len(record.duplicates or []),
    }


def _link_test_case(
    ctx: "RunContext", *, requirement_id: UUID, test_case_id: UUID
) -> tuple[Any, dict]:
    tenant_id, role_code, user_id = _who(ctx)
    requirement_service.link_test_case(
        ctx.db, tenant_id, role_code, user_id, requirement_id, test_case_id
    )
    return None, {"requirement_id": str(requirement_id), "test_case_id": str(test_case_id)}


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool("read_requirement", "L0", "Read a requirement", (), _read_requirement),
        Tool(
            "read_requirement_versions",
            "L0",
            "Read a requirement's version history",
            (),
            _read_requirement_versions,
        ),
        Tool(
            "read_linked_test_cases",
            "L0",
            "List the test cases linked to a requirement",
            (),
            _read_linked_test_cases,
        ),
        Tool("read_test_case", "L0", "Read a test case and its steps", (), _read_test_case),
        Tool("read_defect", "L0", "Read a defect", (), _read_defect),
        Tool(
            "find_defect_records",
            "L0",
            "Find a defect's possible duplicates, related records and regression set",
            (),
            _find_defect_records,
        ),
        Tool(
            "read_status_figures",
            "L0",
            "Read a project's testing figures from the report services",
            (),
            _read_status_figures,
        ),
        Tool(
            "search_tenant_data",
            "L0",
            "Find test cases, requirements and defects matching a question",
            (),
            _search_tenant_data,
        ),
        Tool(
            "search_knowledge",
            "L0",
            "Find passages in approved knowledge documents, with citations",
            ("ai.knowledge.view",),
            _search_knowledge,
        ),
        Tool(
            "evaluate_rules",
            "L0",
            "Evaluate approved insurance rules against facts",
            ("ai.rules.view",),
            _evaluate_rules,
        ),
        Tool(
            "read_knowledge_source",
            "L0",
            "Read a knowledge document's extracted text, page by page",
            ("ai.knowledge.view",),
            _read_knowledge_source,
        ),
        Tool(
            "find_rules",
            "L0",
            "Find the approved insurance rules a text talks about",
            ("ai.rules.view",),
            _find_rules,
        ),
        Tool(
            "find_premium_plan",
            "L0",
            "Find the approved premium plan in force for a date and facts",
            ("ai.rules.view",),
            _find_premium_plan,
        ),
        Tool(
            "calculate_premium",
            "L0",
            "Calculate a premium from an approved plan, step by step",
            ("ai.rules.view",),
            _calculate_premium,
        ),
        Tool(
            "read_document_fields",
            "L0",
            "Read a document's lines page by page and the insurance fields it labels",
            ("ai.knowledge.view",),
            _read_document_fields,
        ),
        Tool(
            "create_requirement_draft",
            "L1",
            "Create a requirement in draft status, for review",
            ("requirement.manage",),
            _create_requirement_draft,
        ),
        Tool(
            "create_test_case_draft",
            "L1",
            "Create a test case in draft status",
            ("testcase.create",),
            _create_test_case_draft,
        ),
        Tool(
            "link_test_case",
            "L1",
            "Link a test case to a requirement",
            ("record.contribute",),
            _link_test_case,
        ),
    )
}

if any(t.level not in ALLOWED_LEVELS for t in TOOLS.values()):  # pragma: no cover
    raise RuntimeError("Only L0 and L1 tools exist until approvals are built (ADR-229)")
