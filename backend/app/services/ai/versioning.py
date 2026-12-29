"""Maker-checker version lifecycle shared by insurance rules (ADR-230) and premium plans
(ADR-232).

A version is drafted, submitted, then approved or rejected by someone other than its
author (an Admin excepted, ADR-165). Once submitted it cannot change (a database trigger
on each version table); a change is a new version. One draft or submitted version per
parent at a time (a partial unique index). Approving a version whose start date falls
inside an approved version with no end date ends that version the day before, so a parent
never has two versions in force on one day; any other overlap is refused.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.models.ai_knowledge import AIKnowledgeSource
from app.services.ai.caller import Caller


@dataclass(frozen=True)
class Lifecycle:
    """How one kind of versioned record plugs into the shared lifecycle."""

    noun: str  # "rule", "premium plan": used in messages
    version_model: Any
    parent_attr: str  # the version's foreign key to its parent, e.g. "rule_id"
    manage: str
    approve: str
    get_parent: Callable[[Session, Caller, UUID], Any]
    audit: Callable[..., None]  # (db, caller, action, parent, **meta)
    out: Callable[[Session, Caller, list[Any]], list[Any]]
    validate: Callable[[Session, Caller, Any], None]


def _now() -> datetime:
    return datetime.now(UTC)


def require(caller: Caller, code: str) -> None:
    if code not in caller.permissions:
        raise ForbiddenError(f"Missing permission: {code}")


def can_decide(caller: Caller, version: Any, approve: str) -> bool:
    return (
        approve in caller.permissions
        and version.status == "pending_approval"
        and (caller.is_admin or version.created_by != caller.user_id)
    )


def overlaps(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return a_from <= (b_to or date.max) and b_from <= (a_to or date.max)


def check_citation(db: Session, caller: Caller, source_id: UUID | None) -> None:
    if source_id is None:
        return
    exists = db.execute(
        select(AIKnowledgeSource.id).where(
            AIKnowledgeSource.tenant_id == caller.tenant_id,
            AIKnowledgeSource.id == source_id,
        )
    ).first()
    if exists is None:
        raise ValidationAppError(
            "The cited document does not exist", fields={"knowledge_source_id": "unknown"}
        )


def get_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID, *, lock: bool
) -> tuple[Any, Any]:
    parent = lc.get_parent(db, caller, parent_id)
    model = lc.version_model
    query = select(model).where(getattr(model, lc.parent_attr) == parent.id, model.id == version_id)
    if lock:
        query = query.with_for_update()
    version = db.execute(query).scalar_one_or_none()
    if version is None:
        raise NotFoundError(f"{lc.noun.capitalize()} version not found")
    return parent, version


def _finish(lc: Lifecycle, db: Session, caller: Caller, version: Any) -> Any:
    db.commit()
    set_tenant_context(db, str(caller.tenant_id))
    return lc.out(db, caller, [version])[0]


def create_version(lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, data: Any) -> Any:
    require(caller, lc.manage)
    parent = lc.get_parent(db, caller, parent_id)
    lc.validate(db, caller, data)
    parent_model = type(parent)
    db.execute(select(parent_model.id).where(parent_model.id == parent.id).with_for_update())
    model = lc.version_model
    number = (
        db.execute(
            select(func.coalesce(func.max(model.version), 0)).where(
                getattr(model, lc.parent_attr) == parent.id
            )
        ).scalar_one()
        + 1
    )
    version = model(
        tenant_id=caller.tenant_id,
        version=number,
        status="draft",
        created_by=caller.user_id,
        **{lc.parent_attr: parent.id},
        **data.model_dump(),
    )
    db.add(version)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            f"This {lc.noun} already has a draft or a version waiting for approval"
        ) from exc
    lc.audit(db, caller, "version_created", parent, version=number)
    return _finish(lc, db, caller, version)


def update_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID, data: Any
) -> Any:
    require(caller, lc.manage)
    parent, version = get_version(lc, db, caller, parent_id, version_id, lock=True)
    if version.status != "draft":
        raise ConflictError("Only a draft can be edited; create a new version instead")
    lc.validate(db, caller, data)
    for name, value in data.model_dump().items():
        setattr(version, name, value)
    lc.audit(db, caller, "version_updated", parent, version=version.version)
    return _finish(lc, db, caller, version)


def delete_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID
) -> None:
    require(caller, lc.manage)
    parent, version = get_version(lc, db, caller, parent_id, version_id, lock=True)
    if version.status != "draft":
        raise ConflictError("Only a draft can be deleted")
    lc.audit(db, caller, "version_deleted", parent, version=version.version)
    db.delete(version)
    db.commit()


def submit_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID
) -> Any:
    require(caller, lc.manage)
    parent, version = get_version(lc, db, caller, parent_id, version_id, lock=True)
    if version.status != "draft":
        raise ConflictError("Only a draft can be submitted")
    version.status = "pending_approval"
    version.submitted_at = _now()
    lc.audit(db, caller, "version_submitted", parent, version=version.version)
    return _finish(lc, db, caller, version)


def approve_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID, note: str | None
) -> Any:
    require(caller, lc.approve)
    parent, version = get_version(lc, db, caller, parent_id, version_id, lock=True)
    if version.status != "pending_approval":
        raise ConflictError("Only a submitted version can be approved")
    if version.created_by == caller.user_id and not caller.is_admin:
        raise ForbiddenError(f"You cannot approve a {lc.noun} version you wrote")
    if version.knowledge_source_id is not None:
        source_status = db.execute(
            select(AIKnowledgeSource.status).where(
                AIKnowledgeSource.id == version.knowledge_source_id
            )
        ).scalar_one_or_none()
        if source_status != "approved":
            raise ConflictError("The cited document must be approved first")

    model = lc.version_model
    approved = (
        db.execute(
            select(model)
            .where(
                getattr(model, lc.parent_attr) == parent.id,
                model.status == "approved",
                model.id != version.id,
            )
            .with_for_update()
        )
        .scalars()
        .all()
    )
    ended: list[int] = []
    for other in approved:
        if not overlaps(
            other.effective_from, other.effective_to, version.effective_from, version.effective_to
        ):
            continue
        if other.effective_to is None and other.effective_from < version.effective_from:
            other.effective_to = version.effective_from - timedelta(days=1)
            ended.append(other.version)
            continue
        raise ConflictError(
            f"The dates overlap version {other.version} "
            f"({other.effective_from} to {other.effective_to or 'open-ended'}). "
            "Give this version different dates"
        )
    version.status = "approved"
    version.decided_by = caller.user_id
    version.decided_at = _now()
    version.decision_note = note
    lc.audit(db, caller, "version_approved", parent, version=version.version, ended_versions=ended)
    return _finish(lc, db, caller, version)


def reject_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID, note: str | None
) -> Any:
    require(caller, lc.approve)
    parent, version = get_version(lc, db, caller, parent_id, version_id, lock=True)
    if version.status != "pending_approval":
        raise ConflictError("Only a submitted version can be rejected")
    if version.created_by == caller.user_id and not caller.is_admin:
        raise ForbiddenError(f"You cannot decide on a {lc.noun} version you wrote")
    if not (note or "").strip():
        raise ValidationAppError("Say why the version is rejected", fields={"note": "required"})
    version.status = "rejected"
    version.decided_by = caller.user_id
    version.decided_at = _now()
    version.decision_note = note
    lc.audit(db, caller, "version_rejected", parent, version=version.version)
    return _finish(lc, db, caller, version)


def retire_version(
    lc: Lifecycle, db: Session, caller: Caller, parent_id: UUID, version_id: UUID, note: str | None
) -> Any:
    require(caller, lc.approve)
    parent, version = get_version(lc, db, caller, parent_id, version_id, lock=True)
    if version.status != "approved":
        raise ConflictError("Only an approved version can be retired")
    version.status = "retired"
    version.retired_at = _now()
    if note:
        version.decision_note = note
    lc.audit(db, caller, "version_retired", parent, version=version.version)
    return _finish(lc, db, caller, version)
