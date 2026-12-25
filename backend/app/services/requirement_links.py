"""ADR-150: which test case links need to be reviewed after a requirement changed.

One definition, used by lists, the requirement page, coverage, the matrix and the test case page.
"""

import re
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import Session

from app.models.requirement import Requirement, RequirementTestCaseLink
from app.models.test_case import TestCase

# The wording the case was agreed to cover, or for an older link the wording when recording
# began, is no longer current. A retired requirement asks for no review.
NEEDS_REVIEW: ColumnElement[bool] = and_(
    Requirement.status != "retired",
    func.coalesce(
        RequirementTestCaseLink.requirement_version_id,
        RequirementTestCaseLink.unrecorded_baseline_version_id,
    )
    != Requirement.current_version_id,
)


def review_counts(db: Session, requirement_ids: Sequence[UUID]) -> dict[UUID, int]:
    """For each requirement, how many of its live linked test cases need review."""
    if not requirement_ids:
        return {}
    rows = db.execute(
        select(RequirementTestCaseLink.requirement_id, func.count(RequirementTestCaseLink.id))
        .join(Requirement, Requirement.id == RequirementTestCaseLink.requirement_id)
        .join(TestCase, TestCase.id == RequirementTestCaseLink.test_case_id)
        .where(RequirementTestCaseLink.requirement_id.in_(requirement_ids), NEEDS_REVIEW)
        .group_by(RequirementTestCaseLink.requirement_id)
    )
    return {requirement_id: count for requirement_id, count in rows}


_REF_SEPARATORS = re.compile(r"[,;\s]+")


def link_by_reference(
    db: Session,
    tenant_id: UUID,
    actor_user_id: UUID,
    project_id: UUID,
    references: Sequence[tuple[UUID, str | None]],
) -> int:
    """Turn the free-text "Requirement / User Story ID" of test cases into real links.

    `references` is (test case id, text typed on the case). Each token of the text that equals
    the display ID of a requirement of the same project (ignoring case) links that case to that
    requirement at the requirement's current version. Anything else stays text. Existing links
    are left alone. Returns how many links were added. The caller commits."""
    wanted: dict[UUID, set[str]] = {}
    for case_id, text in references:
        tokens = {t.upper() for t in _REF_SEPARATORS.split(text or "") if t}
        if tokens:
            wanted[case_id] = tokens
    if not wanted:
        return 0
    all_tokens = set().union(*wanted.values())
    requirements = {
        (r.display_id or "").upper(): r
        for r in db.execute(
            select(Requirement).where(
                Requirement.tenant_id == tenant_id,
                Requirement.project_id == project_id,
                func.upper(Requirement.display_id).in_(all_tokens),
            )
        ).scalars()
    }
    if not requirements:
        return 0
    existing = {
        (requirement_id, test_case_id)
        for requirement_id, test_case_id in db.execute(
            select(
                RequirementTestCaseLink.requirement_id, RequirementTestCaseLink.test_case_id
            ).where(RequirementTestCaseLink.test_case_id.in_(list(wanted)))
        )
    }
    added = 0
    for case_id, tokens in wanted.items():
        for token in sorted(tokens):
            requirement = requirements.get(token)
            if requirement is None or (requirement.id, case_id) in existing:
                continue
            db.add(
                RequirementTestCaseLink(
                    tenant_id=tenant_id,
                    requirement_id=requirement.id,
                    test_case_id=case_id,
                    requirement_version_id=requirement.current_version_id,
                    linked_by=actor_user_id,
                )
            )
            existing.add((requirement.id, case_id))
            added += 1
    if added:
        db.flush()
    return added
