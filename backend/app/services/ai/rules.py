"""Insurance rules (ADR-230): versions, maker-checker approval, effective dates, evaluation.

A rule is a stable key and name; what it says lives in versions. A version is drafted,
tested against sample facts, submitted, then approved or rejected by someone other than
its author (an Admin excepted, ADR-165). Once submitted it cannot change (database
trigger); a change is a new version. Evaluation uses, per rule, the version approved and
in force on the `as_of` date, and is deterministic (`conditions.evaluate_rule`): no model.

Approving a version whose start date falls inside an approved version with no end date
ends that version the day before, so the rule never has two versions in force on one day.
Any other overlap is refused: the author sets an end date instead.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.models.ai_knowledge import AIKnowledgeSource, InsuranceRule, InsuranceRuleVersion
from app.models.identity import User
from app.schemas.ai_knowledge import (
    ConditionCheckOut,
    EvaluateOut,
    RuleCitation,
    RuleCreate,
    RuleDetailOut,
    RuleOut,
    RuleResultOut,
    RuleUpdate,
    RuleVersionDraft,
    RuleVersionOut,
    SuggestedFact,
)
from app.services.ai import conditions, matching, versioning
from app.services.ai.caller import Caller

VIEW, MANAGE, APPROVE = "ai.rules.view", "ai.rules.manage", "ai.rules.approve"
MAX_RULES_EVALUATED = 500


def _require(caller: Caller, code: str) -> None:
    if code not in caller.permissions:
        raise ForbiddenError(f"Missing permission: {code}")


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(db: Session, caller: Caller, action: str, rule: InsuranceRule, **meta: Any) -> None:
    record_audit_event(
        db,
        tenant_id=caller.tenant_id,
        user_id=caller.user_id,
        action=f"ai.rule.{action}",
        entity_type="insurance_rule",
        entity_id=rule.id,
        metadata={"key": rule.key, **meta},
    )


def check_condition(tree: Any) -> ConditionCheckOut:
    try:
        conditions.validate(tree)
    except conditions.ConditionError as exc:
        return ConditionCheckOut(valid=False, error=exc.message, path=exc.path)
    return ConditionCheckOut(
        valid=True, text=conditions.render(tree), facts=conditions.facts_used(tree)
    )


def suggested_facts() -> list[SuggestedFact]:
    return [SuggestedFact(name=n, type=t, description=d) for n, t, d in conditions.SUGGESTED_FACTS]


# --- loading -----------------------------------------------------------------------------


def _get_rule(db: Session, caller: Caller, rule_id: UUID) -> InsuranceRule:
    set_tenant_context(db, str(caller.tenant_id))
    rule = db.execute(
        select(InsuranceRule).where(
            InsuranceRule.tenant_id == caller.tenant_id, InsuranceRule.id == rule_id
        )
    ).scalar_one_or_none()
    if rule is None:
        raise NotFoundError("Rule not found")
    return rule


def in_force(db: Session, tenant_id: UUID, as_of: date) -> dict[UUID, InsuranceRuleVersion]:
    """Rule id → the version approved and in force on `as_of`."""
    rows = db.execute(
        select(InsuranceRuleVersion).where(
            InsuranceRuleVersion.tenant_id == tenant_id,
            InsuranceRuleVersion.status == "approved",
            InsuranceRuleVersion.effective_from <= as_of,
            or_(
                InsuranceRuleVersion.effective_to.is_(None),
                InsuranceRuleVersion.effective_to >= as_of,
            ),
        )
    ).scalars()
    return {v.rule_id: v for v in rows}


# --- serialization -----------------------------------------------------------------------


def _can_decide(caller: Caller, version: InsuranceRuleVersion) -> bool:
    return versioning.can_decide(caller, version, APPROVE)


def _versions_out(
    db: Session, caller: Caller, versions: list[InsuranceRuleVersion]
) -> list[RuleVersionOut]:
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
        RuleVersionOut(
            id=v.id,
            rule_id=v.rule_id,
            version=v.version,
            status=v.status,  # type: ignore[arg-type]
            applicability=v.applicability,
            requirement=v.requirement,
            applicability_text=conditions.render(v.applicability) if v.applicability else None,
            requirement_text=conditions.render(v.requirement),
            facts=conditions.facts_used(
                {"all": [v.applicability, v.requirement]} if v.applicability else v.requirement
            ),
            outcome_on_fail=v.outcome_on_fail,  # type: ignore[arg-type]
            message=v.message,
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
            can_decide=_can_decide(caller, v),
        )
        for v in versions
    ]


def _rules_out(db: Session, caller: Caller, rules: list[InsuranceRule]) -> list[RuleOut]:
    if not rules:
        return []
    ids = [r.id for r in rules]
    current = in_force(db, caller.tenant_id, date.today())
    open_versions = {
        v.rule_id: v
        for v in db.execute(
            select(InsuranceRuleVersion).where(
                InsuranceRuleVersion.rule_id.in_(ids),
                InsuranceRuleVersion.status.in_(("draft", "pending_approval")),
            )
        ).scalars()
    }
    counts = dict(
        db.execute(
            select(InsuranceRuleVersion.rule_id, func.count())
            .where(InsuranceRuleVersion.rule_id.in_(ids))
            .group_by(InsuranceRuleVersion.rule_id)
        )
        .tuples()
        .all()
    )
    out = []
    for r in rules:
        cur, opened = current.get(r.id), open_versions.get(r.id)
        out.append(
            RuleOut(
                id=r.id,
                key=r.key,
                name=r.name,
                category=r.category,  # type: ignore[arg-type]
                description=r.description,
                created_at=r.created_at,
                updated_at=r.updated_at,
                current_version=cur.version if cur else None,
                current_effective_to=cur.effective_to if cur else None,
                open_version=opened.version if opened else None,
                open_status=opened.status if opened else None,  # type: ignore[arg-type]
                versions_count=counts.get(r.id, 0),
            )
        )
    return out


# --- rules -------------------------------------------------------------------------------


def list_rules(
    db: Session,
    caller: Caller,
    *,
    category: str | None = None,
    search: str | None = None,
    awaiting_approval: bool = False,
) -> list[RuleOut]:
    _require(caller, VIEW)
    set_tenant_context(db, str(caller.tenant_id))
    query = select(InsuranceRule).where(InsuranceRule.tenant_id == caller.tenant_id)
    if category:
        query = query.where(InsuranceRule.category == category)
    if search:
        like = f"%{search}%"
        query = query.where(or_(InsuranceRule.name.ilike(like), InsuranceRule.key.ilike(like)))
    if awaiting_approval:
        query = query.where(
            InsuranceRule.id.in_(
                select(InsuranceRuleVersion.rule_id).where(
                    InsuranceRuleVersion.status == "pending_approval"
                )
            )
        )
    rules = db.execute(query.order_by(InsuranceRule.key).limit(1000)).scalars().all()
    return _rules_out(db, caller, list(rules))


def get_rule(db: Session, caller: Caller, rule_id: UUID) -> RuleDetailOut:
    _require(caller, VIEW)
    rule = _get_rule(db, caller, rule_id)
    versions = (
        db.execute(
            select(InsuranceRuleVersion)
            .where(InsuranceRuleVersion.rule_id == rule.id)
            .order_by(InsuranceRuleVersion.version.desc())
        )
        .scalars()
        .all()
    )
    base = _rules_out(db, caller, [rule])[0]
    return RuleDetailOut(**base.model_dump(), versions=_versions_out(db, caller, list(versions)))


def create_rule(db: Session, caller: Caller, data: RuleCreate) -> RuleDetailOut:
    _require(caller, MANAGE)
    set_tenant_context(db, str(caller.tenant_id))
    rule = InsuranceRule(
        tenant_id=caller.tenant_id,
        key=data.key,
        name=data.name,
        category=data.category,
        description=data.description,
        created_by=caller.user_id,
    )
    db.add(rule)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"A rule with the key '{data.key}' already exists") from exc
    _audit(db, caller, "created", rule, name=rule.name, category=rule.category)
    db.commit()
    return get_rule(db, caller, rule.id)


def update_rule(db: Session, caller: Caller, rule_id: UUID, data: RuleUpdate) -> RuleDetailOut:
    _require(caller, MANAGE)
    rule = _get_rule(db, caller, rule_id)
    changes = data.model_dump(exclude_unset=True)
    for name in ("name", "category"):
        if name in changes and changes[name] is None:
            raise ValidationAppError(f"{name} cannot be empty")
    for name, value in changes.items():
        setattr(rule, name, value)
    _audit(db, caller, "updated", rule, fields=sorted(changes))
    db.commit()
    return get_rule(db, caller, rule.id)


# --- versions ----------------------------------------------------------------------------


def _validate_draft(db: Session, caller: Caller, data: RuleVersionDraft) -> None:
    for name in ("applicability", "requirement"):
        tree = getattr(data, name)
        if tree is None:
            continue
        try:
            conditions.validate(tree)
        except conditions.ConditionError as exc:
            raise ValidationAppError(
                f"{name}: {exc.message} (at {exc.path})", fields={name: exc.path}
            ) from exc
    versioning.check_citation(db, caller, data.knowledge_source_id)


def create_version(
    db: Session, caller: Caller, rule_id: UUID, data: RuleVersionDraft
) -> RuleVersionOut:
    return versioning.create_version(LIFECYCLE, db, caller, rule_id, data)


def update_version(
    db: Session, caller: Caller, rule_id: UUID, version_id: UUID, data: RuleVersionDraft
) -> RuleVersionOut:
    return versioning.update_version(LIFECYCLE, db, caller, rule_id, version_id, data)


def delete_version(db: Session, caller: Caller, rule_id: UUID, version_id: UUID) -> None:
    versioning.delete_version(LIFECYCLE, db, caller, rule_id, version_id)


def submit_version(db: Session, caller: Caller, rule_id: UUID, version_id: UUID) -> RuleVersionOut:
    return versioning.submit_version(LIFECYCLE, db, caller, rule_id, version_id)


def approve_version(
    db: Session, caller: Caller, rule_id: UUID, version_id: UUID, note: str | None
) -> RuleVersionOut:
    return versioning.approve_version(LIFECYCLE, db, caller, rule_id, version_id, note)


def reject_version(
    db: Session, caller: Caller, rule_id: UUID, version_id: UUID, note: str | None
) -> RuleVersionOut:
    return versioning.reject_version(LIFECYCLE, db, caller, rule_id, version_id, note)


def retire_version(
    db: Session, caller: Caller, rule_id: UUID, version_id: UUID, note: str | None
) -> RuleVersionOut:
    return versioning.retire_version(LIFECYCLE, db, caller, rule_id, version_id, note)


LIFECYCLE = versioning.Lifecycle(
    noun="rule",
    version_model=InsuranceRuleVersion,
    parent_attr="rule_id",
    manage=MANAGE,
    approve=APPROVE,
    get_parent=lambda db, caller, rule_id: _get_rule(db, caller, rule_id),
    audit=lambda db, caller, action, rule, **meta: _audit(db, caller, action, rule, **meta),
    out=lambda db, caller, versions: _versions_out(db, caller, versions),
    validate=lambda db, caller, data: _validate_draft(db, caller, data),
)


# --- evaluation --------------------------------------------------------------------------


def _citations(db: Session, versions: list[InsuranceRuleVersion]) -> dict[UUID, RuleCitation]:
    ids = {v.knowledge_source_id for v in versions if v.knowledge_source_id}
    if not ids:
        return {}
    titles = dict(
        db.execute(
            select(AIKnowledgeSource.id, AIKnowledgeSource.title).where(
                AIKnowledgeSource.id.in_(ids)
            )
        )
        .tuples()
        .all()
    )
    return {
        v.id: RuleCitation(
            knowledge_source_id=v.knowledge_source_id,
            title=titles.get(v.knowledge_source_id),
            page=v.source_page,
        )
        for v in versions
        if v.knowledge_source_id
    }


def _result(
    rule: InsuranceRule,
    version: InsuranceRuleVersion | None,
    facts: dict,
    citation: RuleCitation | None,
) -> RuleResultOut:
    if version is None:
        return RuleResultOut(
            rule_key=rule.key,
            rule_name=rule.name,
            category=rule.category,  # type: ignore[arg-type]
            version=None,
            result="no_approved_version",
            message=None,
            missing_facts=[],
            invalid_facts=[],
        )
    outcome = conditions.evaluate_rule(
        version.applicability, version.requirement, version.outcome_on_fail, facts
    )
    message = None
    if outcome.result in ("fail", "refer", "warn"):
        message = version.message
    elif outcome.result == "incomplete":
        named = ", ".join(outcome.missing + outcome.invalid)
        message = f"Cannot decide: these facts are missing or of the wrong type: {named}"
    return RuleResultOut(
        rule_key=rule.key,
        rule_name=rule.name,
        category=rule.category,  # type: ignore[arg-type]
        version=version.version,
        result=outcome.result,  # type: ignore[arg-type]
        message=message,
        missing_facts=outcome.missing,
        invalid_facts=outcome.invalid,
        citation=citation,
        trace=outcome.trace,
    )


def evaluate(
    db: Session,
    caller: Caller,
    facts: dict,
    *,
    as_of: date | None = None,
    rule_keys: list[str] | None = None,
    category: str | None = None,
) -> EvaluateOut:
    """Every selected rule, evaluated with the version in force on `as_of` (default today).
    A rule without one says so (`no_approved_version`) instead of being skipped."""
    _require(caller, VIEW)
    set_tenant_context(db, str(caller.tenant_id))
    as_of = as_of or date.today()
    query = select(InsuranceRule).where(InsuranceRule.tenant_id == caller.tenant_id)
    if rule_keys:
        query = query.where(InsuranceRule.key.in_(rule_keys))
    if category:
        query = query.where(InsuranceRule.category == category)
    rules = db.execute(query.order_by(InsuranceRule.key).limit(MAX_RULES_EVALUATED)).scalars().all()
    if rule_keys:
        unknown = sorted(set(rule_keys) - {r.key for r in rules})
        if unknown:
            raise NotFoundError(f"Unknown rule keys: {', '.join(unknown)}")
    current = in_force(db, caller.tenant_id, as_of)
    citations = _citations(db, list(current.values()))
    results = []
    for rule in rules:
        version = current.get(rule.id)
        results.append(
            _result(rule, version, facts, citations.get(version.id) if version else None)
        )
    return EvaluateOut(
        as_of=as_of, results=results, summary=dict(Counter(r.result for r in results))
    )


def try_version(
    db: Session, caller: Caller, rule_id: UUID, version_id: UUID, facts: dict
) -> RuleResultOut:
    """One version of any status against sample facts: how a draft is checked before it is
    submitted. Nothing is stored."""
    _require(caller, VIEW)
    rule, version = versioning.get_version(LIFECYCLE, db, caller, rule_id, version_id, lock=False)
    citation = _citations(db, [version]).get(version.id)
    return _result(rule, version, facts, citation)


# --- finding rules for a text (ADR-231) -----------------------------------------------------


@dataclass(frozen=True)
class RuleMatch:
    """An approved, in-force rule that a text seems to talk about, in a form an agent can
    read: the conditions rendered as text, never the raw JSON."""

    rule_key: str
    name: str
    category: str
    version: int
    applies_when: str | None
    requires: str
    outcome_on_fail: str
    message: str
    citation: RuleCitation | None
    score: int


def find_rules(
    db: Session,
    caller: Caller,
    text: str,
    *,
    as_of: date | None = None,
    limit: int = 5,
) -> list[RuleMatch]:
    """The approved rules in force on `as_of` whose key, name, category, description or
    facts share the most terms with `text` (deterministic, `matching.terms`). A rule needs
    two shared terms, or one when the text has only one or two. No match: an empty list,
    which callers report as "not covered by an approved rule"."""
    _require(caller, VIEW)
    set_tenant_context(db, str(caller.tenant_id))
    wanted = matching.terms(text)
    if not wanted:
        return []
    needed = 1 if len(wanted) <= 2 else 2
    current = in_force(db, caller.tenant_id, as_of or date.today())
    if not current:
        return []
    rules = db.execute(select(InsuranceRule).where(InsuranceRule.id.in_(current))).scalars().all()
    scored: list[tuple[int, InsuranceRule, InsuranceRuleVersion]] = []
    for rule in rules:
        version = current[rule.id]
        facts = " ".join(
            conditions.facts_used(version.requirement)
            + (conditions.facts_used(version.applicability) if version.applicability else [])
        )
        described = f"{rule.key} {rule.name} {rule.category} {rule.description or ''} {facts}"
        score = matching.overlap(wanted, matching.terms(described))
        if score >= needed:
            scored.append((score, rule, version))
    scored.sort(key=lambda item: (-item[0], item[1].key))
    chosen = scored[: max(limit, 1)]
    citations = _citations(db, [v for _, _, v in chosen])
    return [
        RuleMatch(
            rule_key=rule.key,
            name=rule.name,
            category=rule.category,
            version=version.version,
            applies_when=(
                conditions.render(version.applicability) if version.applicability else None
            ),
            requires=conditions.render(version.requirement),
            outcome_on_fail=version.outcome_on_fail,
            message=version.message,
            citation=citations.get(version.id),
            score=score,
        )
        for score, rule, version in chosen
    ]
