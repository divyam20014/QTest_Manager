"""Possible-duplicate detection."""

from datetime import datetime
from typing import cast
from uuid import UUID

from rapidfuzz import fuzz
from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from app.core.field_standards import (
    CLOSED_DEFECT_STATUSES,
)
from app.models.defect import Defect
from app.schemas.defect import (
    DefectStatus,
    PossibleDuplicateOut,
)
from app.services.defect_service.access import get_defect

DUPLICATE_SIMILARITY_THRESHOLD = 70.0
DUPLICATE_MAX_RESULTS = 5


def _similarity_text(defect: Defect) -> str:
    return f"{defect.title} {defect.description or ''}".strip()


def find_possible_duplicates(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    defect_id: UUID,
) -> list[PossibleDuplicateOut]:
    """Tier 2 duplicate-defect detection: a text-similarity heuristic
    (rapidfuzz token_sort_ratio on title+description), scored against other
    open defects in the same project -- suggestion only, the caller decides
    whether to link/merge. Never crosses project or tenant boundaries."""
    defect = get_defect(db, tenant_id, role_code, user_id, defect_id)
    return _score_duplicates(db, defect.project_id, _similarity_text(defect), exclude_id=defect.id)


def score_duplicates(
    db: Session,
    project_id: UUID,
    text: str,
    *,
    exclude_id: UUID | None,
    include_closed_since: datetime | None = None,
) -> list[tuple[Defect, float]]:
    """The defects of the project most like `text`, best first: open ones and, with
    `include_closed_since`, those closed since then too (ADR-233: a match there may be a
    regression of a fixed defect)."""
    is_open: ColumnElement[bool] = Defect.status.notin_(CLOSED_DEFECT_STATUSES)
    if include_closed_since is not None:
        is_open = or_(
            is_open,
            and_(
                Defect.status.in_(CLOSED_DEFECT_STATUSES),
                Defect.closed_at >= include_closed_since,
            ),
        )
    candidates = db.execute(
        select(Defect).where(Defect.project_id == project_id, is_open)
    ).scalars()

    scored: list[tuple[Defect, float]] = []
    for candidate in candidates:
        if exclude_id is not None and candidate.id == exclude_id:
            continue
        score = fuzz.token_sort_ratio(text, _similarity_text(candidate))
        if score >= DUPLICATE_SIMILARITY_THRESHOLD:
            scored.append((candidate, round(score, 1)))

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:DUPLICATE_MAX_RESULTS]


def _score_duplicates(
    db: Session, project_id: UUID, text: str, *, exclude_id: UUID | None
) -> list[PossibleDuplicateOut]:
    return [
        PossibleDuplicateOut(
            defect_id=candidate.id,
            title=candidate.title,
            status=cast(DefectStatus, candidate.status),
            similarity=score,
        )
        for candidate, score in score_duplicates(db, project_id, text, exclude_id=exclude_id)
    ]
