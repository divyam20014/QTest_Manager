"""Premium plans (ADR-232): versions, maker-checker approval, effective dates, calculation.

A plan is a stable key and name for one insurer's product; what it calculates lives in
versions (rate tables, formula steps and rounding, `premium.py`). The lifecycle is the
insurance rules' one (`versioning.py`), under the same permissions: `ai.rules.view` to see
and try, `ai.rules.manage` to write, `ai.rules.approve` to decide.

A calculation uses the version approved and in force on the `as_of` date. Which plan
applies is either named (`plan_key`) or found from the versions' applicability conditions:
exactly one must match, so a premium is never calculated from a plan picked by guesswork.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models.ai_knowledge import AIKnowledgeSource, PremiumPlan, PremiumPlanVersion
from app.models.identity import User
from app.schemas.ai_insurance import (
    PlanCheckOut,
    PlanStepOut,
    PremiumPlanCreate,
    PremiumPlanDetailOut,
    PremiumPlanOut,
    PremiumPlanUpdate,
    PremiumPlanVersionDraft,
    PremiumPlanVersionOut,
)
from app.services.ai import conditions, premium, versioning
from app.services.ai.caller import Caller

VIEW, MANAGE, APPROVE = "ai.rules.view", "ai.rules.manage", "ai.rules.approve"


def _audit(db: Session, caller: Caller, action: str, plan: PremiumPlan, **meta: Any) -> None:
    record_audit_event(
        db,
        tenant_id=caller.tenant_id,
        user_id=caller.user_id,
        action=f"ai.premium_plan.{action}",
        entity_type="premium_plan",
        entity_id=plan.id,
        metadata={"key": plan.key, **meta},
    )


def _get_plan(db: Session, caller: Caller, plan_id: UUID) -> PremiumPlan:
    set_tenant_context(db, str(caller.tenant_id))
    plan = db.execute(
        select(PremiumPlan).where(
            PremiumPlan.tenant_id == caller.tenant_id, PremiumPlan.id == plan_id
        )
    ).scalar_one_or_none()
    if plan is None:
        raise NotFoundError("Premium plan not found")
    return plan


def in_force(db: Session, tenant_id: UUID, as_of: date) -> dict[UUID, PremiumPlanVersion]:
    """Plan id → the version approved and in force on `as_of`."""
    rows = db.execute(
        select(PremiumPlanVersion).where(
            PremiumPlanVersion.tenant_id == tenant_id,
            PremiumPlanVersion.status == "approved",
            PremiumPlanVersion.effective_from <= as_of,
            or_(
                PremiumPlanVersion.effective_to.is_(None),
                PremiumPlanVersion.effective_to >= as_of,
            ),
        )
    ).scalars()
    return {v.plan_id: v for v in rows}


# --- checking ------------------------------------------------------------------------------


def _steps(definition: dict) -> list[PlanStepOut]:
    return [
        PlanStepOut(
            key=s["key"],
            label=s["label"],
            component=s.get("component"),
            formula=premium.render(s["expr"])
            + (f", only when {conditions.render(s['when'])}" if s.get("when") else ""),
        )
        for s in definition.get("steps") or []
    ]


def check_definition(definition: Any) -> PlanCheckOut:
    try:
        premium.validate(definition)
    except premium.PlanError as exc:
        return PlanCheckOut(valid=False, error=exc.message, path=exc.path)
    return PlanCheckOut(valid=True, summary=premium.summary(definition), steps=_steps(definition))


def _validate_draft(db: Session, caller: Caller, data: PremiumPlanVersionDraft) -> None:
    try:
        premium.validate(data.definition)
    except premium.PlanError as exc:
        raise ValidationAppError(
            f"definition: {exc.message} (at {exc.path})", fields={"definition": exc.path}
        ) from exc
    if data.applicability is not None:
        try:
            conditions.validate(data.applicability)
        except conditions.ConditionError as exc:
            raise ValidationAppError(
                f"applicability: {exc.message} (at {exc.path})",
                fields={"applicability": exc.path},
            ) from exc
    versioning.check_citation(db, caller, data.knowledge_source_id)


# --- serialization -----------------------------------------------------------------------


def _versions_out(
    db: Session, caller: Caller, versions: list[PremiumPlanVersion]
) -> list[PremiumPlanVersionOut]:
    if not versions:
        return []
    user_ids = {v.created_by for v in versions} | {v.decided_by for v in versions if v.decided_by}
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).tuples().all())
    source_ids = {v.knowledge_source_id for v in versions if v.knowledge_source_id}
    titles = (
        dict(
            db.execute(
                select(AIKnowledgeSource.id, AIKnowledgeSource.title).where(
                    AIKnowledgeSource.id.in_(source_ids)
                )
            )
            .tuples()
            .all()
        )
        if source_ids
        else {}
    )
    return [
        PremiumPlanVersionOut(
            id=v.id,
            plan_id=v.plan_id,
            version=v.version,
            status=v.status,  # type: ignore[arg-type]
            applicability=v.applicability,
            applicability_text=conditions.render(v.applicability) if v.applicability else None,
            definition=v.definition,
            steps=_steps(v.definition),
            summary=premium.summary(v.definition),
            effective_from=v.effective_from,
            effective_to=v.effective_to,
            knowledge_source_id=v.knowledge_source_id,
            knowledge_source_title=titles.get(v.knowledge_source_id)
            if v.knowledge_source_id
            else None,
            source_page=v.source_page,
            change_note=v.change_note,
            created_by=v.created_by,
            created_by_name=names.get(v.created_by),
            created_at=v.created_at,
            submitted_at=v.submitted_at,
            decided_by=v.decided_by,
            decided_by_name=names.get(v.decided_by) if v.decided_by else None,
            decided_at=v.decided_at,
            decision_note=v.decision_note,
            retired_at=v.retired_at,
            can_decide=versioning.can_decide(caller, v, APPROVE),
        )
        for v in versions
    ]


def _plans_out(db: Session, caller: Caller, plans: list[PremiumPlan]) -> list[PremiumPlanOut]:
    if not plans:
        return []
    ids = [p.id for p in plans]
    current = in_force(db, caller.tenant_id, date.today())
    open_versions = {
        v.plan_id: v
        for v in db.execute(
            select(PremiumPlanVersion).where(
                PremiumPlanVersion.plan_id.in_(ids),
                PremiumPlanVersion.status.in_(("draft", "pending_approval")),
            )
        ).scalars()
    }
    counts = dict(
        db.execute(
            select(PremiumPlanVersion.plan_id, func.count())
            .where(PremiumPlanVersion.plan_id.in_(ids))
            .group_by(PremiumPlanVersion.plan_id)
        )
        .tuples()
        .all()
    )
    out = []
    for p in plans:
        cur, opened = current.get(p.id), open_versions.get(p.id)
        out.append(
            PremiumPlanOut(
                id=p.id,
                key=p.key,
                name=p.name,
                insurer=p.insurer,
                product=p.product,
                description=p.description,
                created_at=p.created_at,
                updated_at=p.updated_at,
                current_version=cur.version if cur else None,
                current_effective_to=cur.effective_to if cur else None,
                open_version=opened.version if opened else None,
                open_status=opened.status if opened else None,  # type: ignore[arg-type]
                versions_count=counts.get(p.id, 0),
            )
        )
    return out


# --- plans -------------------------------------------------------------------------------


def list_plans(
    db: Session, caller: Caller, *, search: str | None = None, awaiting_approval: bool = False
) -> list[PremiumPlanOut]:
    versioning.require(caller, VIEW)
    set_tenant_context(db, str(caller.tenant_id))
    query = select(PremiumPlan).where(PremiumPlan.tenant_id == caller.tenant_id)
    if search:
        like = f"%{search}%"
        query = query.where(
            or_(
                PremiumPlan.name.ilike(like),
                PremiumPlan.key.ilike(like),
                PremiumPlan.insurer.ilike(like),
                PremiumPlan.product.ilike(like),
            )
        )
    if awaiting_approval:
        query = query.where(
            PremiumPlan.id.in_(
                select(PremiumPlanVersion.plan_id).where(
                    PremiumPlanVersion.status == "pending_approval"
                )
            )
        )
    plans = db.execute(query.order_by(PremiumPlan.key).limit(1000)).scalars().all()
    return _plans_out(db, caller, list(plans))


def get_plan(db: Session, caller: Caller, plan_id: UUID) -> PremiumPlanDetailOut:
    versioning.require(caller, VIEW)
    plan = _get_plan(db, caller, plan_id)
    versions = (
        db.execute(
            select(PremiumPlanVersion)
            .where(PremiumPlanVersion.plan_id == plan.id)
            .order_by(PremiumPlanVersion.version.desc())
        )
        .scalars()
        .all()
    )
    base = _plans_out(db, caller, [plan])[0]
    return PremiumPlanDetailOut(
        **base.model_dump(), versions=_versions_out(db, caller, list(versions))
    )


def create_plan(db: Session, caller: Caller, data: PremiumPlanCreate) -> PremiumPlanDetailOut:
    versioning.require(caller, MANAGE)
    set_tenant_context(db, str(caller.tenant_id))
    plan = PremiumPlan(tenant_id=caller.tenant_id, created_by=caller.user_id, **data.model_dump())
    db.add(plan)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"A premium plan with the key '{data.key}' already exists") from exc
    _audit(db, caller, "created", plan, name=plan.name)
    db.commit()
    return get_plan(db, caller, plan.id)


def update_plan(
    db: Session, caller: Caller, plan_id: UUID, data: PremiumPlanUpdate
) -> PremiumPlanDetailOut:
    versioning.require(caller, MANAGE)
    plan = _get_plan(db, caller, plan_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise ValidationAppError("name cannot be empty")
    for name, value in changes.items():
        setattr(plan, name, value)
    _audit(db, caller, "updated", plan, fields=sorted(changes))
    db.commit()
    return get_plan(db, caller, plan.id)


# --- versions ----------------------------------------------------------------------------

LIFECYCLE = versioning.Lifecycle(
    noun="premium plan",
    version_model=PremiumPlanVersion,
    parent_attr="plan_id",
    manage=MANAGE,
    approve=APPROVE,
    get_parent=lambda db, caller, plan_id: _get_plan(db, caller, plan_id),
    audit=lambda db, caller, action, plan, **meta: _audit(db, caller, action, plan, **meta),
    out=lambda db, caller, versions: _versions_out(db, caller, versions),
    validate=lambda db, caller, data: _validate_draft(db, caller, data),
)


def create_version(
    db: Session, caller: Caller, plan_id: UUID, data: PremiumPlanVersionDraft
) -> PremiumPlanVersionOut:
    return versioning.create_version(LIFECYCLE, db, caller, plan_id, data)


def update_version(
    db: Session, caller: Caller, plan_id: UUID, version_id: UUID, data: PremiumPlanVersionDraft
) -> PremiumPlanVersionOut:
    return versioning.update_version(LIFECYCLE, db, caller, plan_id, version_id, data)


def delete_version(db: Session, caller: Caller, plan_id: UUID, version_id: UUID) -> None:
    versioning.delete_version(LIFECYCLE, db, caller, plan_id, version_id)


def submit_version(
    db: Session, caller: Caller, plan_id: UUID, version_id: UUID
) -> PremiumPlanVersionOut:
    return versioning.submit_version(LIFECYCLE, db, caller, plan_id, version_id)


def approve_version(
    db: Session, caller: Caller, plan_id: UUID, version_id: UUID, note: str | None
) -> PremiumPlanVersionOut:
    return versioning.approve_version(LIFECYCLE, db, caller, plan_id, version_id, note)


def reject_version(
    db: Session, caller: Caller, plan_id: UUID, version_id: UUID, note: str | None
) -> PremiumPlanVersionOut:
    return versioning.reject_version(LIFECYCLE, db, caller, plan_id, version_id, note)


def retire_version(
    db: Session, caller: Caller, plan_id: UUID, version_id: UUID, note: str | None
) -> PremiumPlanVersionOut:
    return versioning.retire_version(LIFECYCLE, db, caller, plan_id, version_id, note)


def try_version(
    db: Session, caller: Caller, plan_id: UUID, version_id: UUID, inputs: dict
) -> dict[str, Any]:
    """Any version, even a draft, calculated with sample inputs. Nothing is stored."""
    versioning.require(caller, VIEW)
    _, version = versioning.get_version(LIFECYCLE, db, caller, plan_id, version_id, lock=False)
    return premium.calculate(version.definition, inputs).as_json()


# --- choosing the plan for a calculation ---------------------------------------------------


@dataclass
class ChosenPlan:
    plan: PremiumPlan
    version: PremiumPlanVersion
    citation: dict[str, Any] | None

    def describe(self) -> dict[str, Any]:
        return {
            "key": self.plan.key,
            "name": self.plan.name,
            "insurer": self.plan.insurer,
            "product": self.plan.product,
            "version": self.version.version,
            "effective_from": self.version.effective_from.isoformat(),
            "effective_to": self.version.effective_to.isoformat()
            if self.version.effective_to
            else None,
            "citation": self.citation,
        }


class PlanNotFound(ConflictError):  # noqa: N818 -- an API error
    pass


def _citation(db: Session, version: PremiumPlanVersion) -> dict[str, Any] | None:
    if version.knowledge_source_id is None:
        return None
    title = db.execute(
        select(AIKnowledgeSource.title).where(AIKnowledgeSource.id == version.knowledge_source_id)
    ).scalar_one_or_none()
    return {
        "knowledge_source_id": str(version.knowledge_source_id),
        "title": title,
        "page": version.source_page,
    }


def choose(
    db: Session, caller: Caller, *, plan_key: str | None, as_of: date, facts: dict
) -> ChosenPlan:
    """The approved plan version in force on `as_of`: the named plan, or the one plan whose
    applicability matches the facts. Raises PlanNotFound naming the reason and candidates."""
    versioning.require(caller, VIEW)
    set_tenant_context(db, str(caller.tenant_id))
    current = in_force(db, caller.tenant_id, as_of)
    plans = {
        p.id: p
        for p in db.execute(
            select(PremiumPlan).where(PremiumPlan.tenant_id == caller.tenant_id)
        ).scalars()
    }
    if plan_key:
        plan = next((p for p in plans.values() if p.key == plan_key), None)
        if plan is None:
            raise PlanNotFound(f"No premium plan has the key '{plan_key}'")
        version = current.get(plan.id)
        if version is None:
            raise PlanNotFound(
                f"Premium plan '{plan_key}' has no approved version in force on {as_of}"
            )
        return ChosenPlan(plan, version, _citation(db, version))

    matching: list[tuple[PremiumPlan, PremiumPlanVersion]] = []
    undecided: list[str] = []
    for plan_id, version in current.items():
        plan = plans[plan_id]
        if version.applicability is None:
            matching.append((plan, version))
            continue
        verdict = conditions.evaluate(version.applicability, facts).value
        if verdict is True:
            matching.append((plan, version))
        elif verdict is None:
            undecided.append(plan.key)
    if len(matching) == 1 and not undecided:
        plan, version = matching[0]
        return ChosenPlan(plan, version, _citation(db, version))
    if not matching and not undecided:
        raise PlanNotFound(f"No approved premium plan in force on {as_of} applies to these facts")
    names = sorted(p.key for p, _ in matching) + sorted(undecided)
    raise PlanNotFound(
        "More than one premium plan may apply ("
        + ", ".join(names)
        + "). Choose one with plan_key, or give the facts their applicability needs."
    )
