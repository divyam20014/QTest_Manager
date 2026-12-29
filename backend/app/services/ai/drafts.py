"""AI draft records (ADR-231): what an AI run created, for people to review.

Every requirement or test case an agent creates as a draft gets an `ai_draft_records` row
with what its reviewer needs: the citation to the document page it came from, the BRD
reference, domain findings and possible duplicates. The Reviews tab (`reviews.py`) reads
and decides them. This module is used by the tools and handlers while a run works.

Duplicates use the same method as defects (ADR-047): rapidfuzz `token_sort_ratio` on
title and description, within one project, as a suggestion only.
"""

from typing import Any
from uuid import UUID

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ai_platform import AIDraftRecord
from app.models.requirement import Requirement, RequirementVersion
from app.models.test_case import TestCase, TestCaseVersion

SIMILARITY_THRESHOLD = 70.0
MAX_SIMILAR = 3
_MAX_CANDIDATES = 5000


def register(
    db: Session,
    *,
    tenant_id: UUID,
    project_id: UUID,
    execution_id: UUID,
    entity_type: str,
    entity_id: UUID,
    title: str,
    parent_id: UUID | None = None,
    source_ref: str | None = None,
    citation: dict | None = None,
    findings: list | None = None,
    duplicates: list | None = None,
    meta: dict | None = None,
) -> AIDraftRecord:
    record = AIDraftRecord(
        tenant_id=tenant_id,
        project_id=project_id,
        execution_id=execution_id,
        entity_type=entity_type,
        entity_id=entity_id,
        parent_id=parent_id,
        status="pending",
        title=title[:500],
        source_ref=(source_ref or None) and source_ref[:100],
        citation=citation,
        findings=findings,
        duplicates=duplicates,
        meta=meta,
    )
    db.add(record)
    db.flush()
    return record


def _candidates(
    db: Session, project_id: UUID, entity_type: str
) -> list[tuple[UUID, str | None, str, str]]:
    """(id, display id, title, comparison text) of the project's live records."""
    if entity_type == "requirement":
        rows = db.execute(
            select(
                Requirement.id,
                Requirement.display_id,
                Requirement.title,
                RequirementVersion.description,
            )
            .join(RequirementVersion, RequirementVersion.id == Requirement.current_version_id)
            .where(Requirement.project_id == project_id, Requirement.deleted_at.is_(None))
            .limit(_MAX_CANDIDATES)
        ).all()
    else:
        rows = db.execute(
            select(TestCase.id, TestCase.display_id, TestCase.title, TestCaseVersion.description)
            .join(TestCaseVersion, TestCaseVersion.id == TestCase.current_version_id)
            .where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None))
            .limit(_MAX_CANDIDATES)
        ).all()
    return [
        (rid, display, title, f"{title} {desc or ''}".strip()) for rid, display, title, desc in rows
    ]


def similar(
    db: Session,
    *,
    project_id: UUID,
    entity_type: str,
    title: str,
    text: str,
    exclude_ids: set[UUID] | frozenset[UUID] = frozenset(),
) -> list[dict[str, Any]]:
    """Up to three records of the project that look like this one, best first. The
    score is the better of title against title and full text against full text, so a
    record with a long description still matches one that has only a title."""
    title, text = (title or "").strip(), (text or "").strip()
    if not title and not text:
        return []
    scored: list[tuple[float, str, dict[str, Any]]] = []
    for rid, display, other_title, other in _candidates(db, project_id, entity_type):
        if rid in exclude_ids:
            continue
        score = max(
            fuzz.token_sort_ratio(title, other_title) if title else 0.0,
            fuzz.token_sort_ratio(text, other) if text else 0.0,
        )
        if score >= SIMILARITY_THRESHOLD:
            item = {
                "id": str(rid),
                "display_id": display,
                "title": other_title,
                "score": round(score),
            }
            scored.append((score, other_title, item))
    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return [item for _, _, item in scored[:MAX_SIMILAR]]


def records_of(db: Session, execution_id: UUID) -> list[AIDraftRecord]:
    return list(
        db.execute(
            select(AIDraftRecord)
            .where(AIDraftRecord.execution_id == execution_id)
            .order_by(AIDraftRecord.created_at, AIDraftRecord.id)
        )
        .scalars()
        .all()
    )
