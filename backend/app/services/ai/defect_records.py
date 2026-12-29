"""What code finds about a defect (ADR-233): completeness, possible duplicates, related test
cases and requirements, and the regression set. No model is involved; everything runs as
the initiating user, so a scoped tester sees only test cases they may see. Called through
the `find_defect_records` tool.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rapidfuzz import fuzz
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.field_standards import CLOSED_DEFECT_STATUSES
from app.models.defect import Defect, DefectLink
from app.models.requirement import Requirement, RequirementTestCaseLink
from app.models.test_case import TestCase
from app.services import tester_visibility
from app.services.ai.keywords import extract_keywords
from app.services.defect_service.duplicates import score_duplicates

CLOSED_DUPLICATE_DAYS = 90
RELATED_PER_KIND = 5
RELATED_MIN_SCORE = 50.0
REGRESSION_MAX = 20
_CANDIDATES = 100
_GENERIC_TITLES = frozenset(
    "bug error issue problem defect broken crash fails failed failure not working "
    "doesnt work does not work".split()
)


class Actor(Protocol):
    @property
    def tenant_id(self) -> UUID: ...
    @property
    def user_id(self) -> UUID: ...
    @property
    def role_code(self) -> str: ...


# --- completeness ------------------------------------------------------------------------


def _has_text(value: str | None, minimum: int = 1) -> bool:
    return value is not None and len(value.strip()) >= minimum


def steps_text(defect: Defect) -> str:
    if defect.repro_steps:
        parts = []
        for i, step in enumerate(defect.repro_steps, start=1):
            action = str(step.get("action") or step.get("step") or "").strip()
            if action:
                parts.append(f"{i}. {action}")
        if parts:
            return " ".join(parts)
    return (defect.steps_to_reproduce or "").strip()


def completeness(defect: Defect, has_linked_test: bool) -> list[dict[str, str]]:
    """What a developer would ask for before starting. `required` findings make the defect
    incomplete; `recommended` ones do not."""
    findings: list[dict[str, str]] = []

    def add(field: str, level: str, message: str) -> None:
        findings.append({"field": field, "level": level, "message": message})

    words = [w for w in defect.title.lower().replace("'", "").split() if w]
    if len(words) < 4 or " ".join(words) in _GENERIC_TITLES or set(words) <= _GENERIC_TITLES:
        add("title", "recommended", "The title is short or generic; say what fails and where.")
    if not _has_text(defect.description, 20):
        add("description", "required", "Describe the problem in a sentence or two.")
    if not steps_text(defect):
        add("steps_to_reproduce", "required", "List the steps that reproduce the problem.")
    if not _has_text(defect.actual_result):
        add("actual_result", "required", "Say what actually happened.")
    if not _has_text(defect.expected_result):
        add("expected_result", "required", "Say what should have happened.")
    if not _has_text(defect.environment) and defect.environment_id is None:
        add("environment", "recommended", "Name the environment where it was found.")
    if not _has_text(defect.build_found) and defect.found_in_build_id is None:
        add("build_found", "recommended", "Name the build where it was found.")
    if not has_linked_test:
        add("test_case", "recommended", "Link the test case or run that found it.")
    return findings


# --- related records ---------------------------------------------------------------------


def _linked_case_ids(db: Session, defect: Defect) -> set[UUID]:
    ids = {defect.test_case_id} if defect.test_case_id else set()
    ids |= set(
        db.execute(
            select(DefectLink.linkable_id).where(
                DefectLink.defect_id == defect.id, DefectLink.linkable_type == "test_case"
            )
        ).scalars()
    )
    return ids


def _has_linked_test(db: Session, defect: Defect, case_ids: set[UUID]) -> bool:
    if case_ids or defect.test_run_case_id or defect.test_run_id:
        return True
    return (
        db.execute(
            select(DefectLink.id)
            .where(
                DefectLink.defect_id == defect.id,
                DefectLink.linkable_type.in_(("execution_step", "test_run_case")),
            )
            .limit(1)
        ).first()
        is not None
    )


def _case_query(db: Session, actor: Actor, project_id: UUID):  # type: ignore[no-untyped-def]
    """Test cases of the project that the initiating user may see."""
    query = select(TestCase).where(
        TestCase.tenant_id == actor.tenant_id,
        TestCase.project_id == project_id,
        TestCase.archived_at.is_(None),
    )
    return tester_visibility.scope_case_query(
        db, actor.tenant_id, actor.role_code, actor.user_id, query
    )


def _score(title: str, other: str) -> float:
    return round(float(fuzz.token_set_ratio(title.lower(), other.lower())), 1)


def related_records(
    db: Session, actor: Actor, defect: Defect, linked_case_ids: set[UUID]
) -> dict[str, list[dict[str, Any]]]:
    """Test cases and requirements whose titles share the defect's key words."""
    keywords = extract_keywords(defect.title)
    if not keywords:
        return {"test_cases": [], "requirements": []}
    title_filter = [TestCase.title.ilike(f"%{kw}%") for kw in keywords]
    cases = db.execute(
        _case_query(db, actor, defect.project_id).where(or_(*title_filter)).limit(_CANDIDATES)
    ).scalars()
    scored_cases = [
        {
            "id": str(c.id),
            "display_id": c.display_id,
            "title": c.title,
            "status": c.status,
            "score": _score(defect.title, c.title),
        }
        for c in cases
        if c.id not in linked_case_ids
    ]
    requirements = db.execute(
        select(Requirement)
        .where(
            Requirement.tenant_id == actor.tenant_id,
            Requirement.project_id == defect.project_id,
            or_(*[Requirement.title.ilike(f"%{kw}%") for kw in keywords]),
        )
        .limit(_CANDIDATES)
    ).scalars()
    scored_requirements = [
        {
            "id": str(r.id),
            "display_id": r.display_id,
            "title": r.title,
            "status": r.status,
            "score": _score(defect.title, r.title),
        }
        for r in requirements
    ]

    def top(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kept = [r for r in rows if r["score"] >= RELATED_MIN_SCORE]
        kept.sort(key=lambda r: (-r["score"], r["title"]))
        return kept[:RELATED_PER_KIND]

    return {"test_cases": top(scored_cases), "requirements": top(scored_requirements)}


def regression_set(
    db: Session, actor: Actor, defect: Defect, linked_case_ids: set[UUID]
) -> list[dict[str, Any]]:
    """The test cases to rerun once the defect is fixed, each with why."""
    reasons: dict[UUID, str] = {cid: "Linked to this defect" for cid in linked_case_ids}
    if linked_case_ids:
        links = db.execute(
            select(
                RequirementTestCaseLink.requirement_id, Requirement.display_id, Requirement.title
            )
            .join(Requirement, Requirement.id == RequirementTestCaseLink.requirement_id)
            .where(RequirementTestCaseLink.test_case_id.in_(linked_case_ids))
        ).all()
        names = {row.requirement_id: row.display_id or row.title for row in links}
        if names:
            for case_id, requirement_id in db.execute(
                select(RequirementTestCaseLink.test_case_id, RequirementTestCaseLink.requirement_id)
                .where(RequirementTestCaseLink.requirement_id.in_(names))
                .order_by(RequirementTestCaseLink.linked_at)
            ).all():
                reasons.setdefault(
                    case_id, f"Covers the same requirement ({names[requirement_id]})"
                )
    if defect.module_id is not None:
        for case_id in db.execute(
            _case_query(db, actor, defect.project_id)
            .where(TestCase.module_id == defect.module_id)
            .with_only_columns(TestCase.id)
            .order_by(TestCase.display_seq)
            .limit(REGRESSION_MAX)
        ).scalars():
            reasons.setdefault(case_id, "In the same module")
    if not reasons:
        return []
    visible = {
        c.id: c
        for c in db.execute(
            _case_query(db, actor, defect.project_id).where(TestCase.id.in_(reasons))
        ).scalars()
    }
    order = list(reasons)
    rows = [
        {
            "id": str(cid),
            "display_id": visible[cid].display_id,
            "title": visible[cid].title,
            "status": visible[cid].status,
            "reason": reasons[cid],
        }
        for cid in order
        if cid in visible
    ]
    return rows[:REGRESSION_MAX]


def similar_defects(db: Session, defect: Defect) -> list[dict[str, Any]]:
    since = datetime.now(UTC) - timedelta(days=CLOSED_DUPLICATE_DAYS)
    text = f"{defect.title} {defect.description or ''}".strip()
    rows = score_duplicates(
        db, defect.project_id, text, exclude_id=defect.id, include_closed_since=since
    )
    return [
        {
            "id": str(d.id),
            "display_id": d.display_id,
            "title": d.title,
            "status": d.status,
            "similarity": score,
            "closed": d.status in CLOSED_DEFECT_STATUSES,
        }
        for d, score in rows
    ]


def find(db: Session, actor: Actor, defect: Defect) -> dict[str, Any]:
    case_ids = _linked_case_ids(db, defect)
    return {
        "completeness": completeness(defect, _has_linked_test(db, defect, case_ids)),
        "duplicates": similar_defects(db, defect),
        "related": related_records(db, actor, defect, case_ids),
        "regression_set": regression_set(db, actor, defect, case_ids),
    }
