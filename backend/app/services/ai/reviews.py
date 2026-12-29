"""The Reviews tab (ADR-231): people decide what AI runs created as drafts.

**Keep** marks a draft accepted and changes nothing else: the requirement or test case
then goes through its usual workflow (submit for review, approve) from its own page or,
for test cases, from Reviews through the existing submit endpoint. **Discard** deletes
the draft through the same service and with the same permission as deleting it from its
own page, and only while it is still a draft: once someone has moved it on, it is managed
from its own page. Discarding a requirement discards its pending test cases too.

Visibility follows the projects: a Tester sees the drafts of projects they are on. Anyone
on the project with the right permission may decide, not only the person who ran the AI.
"""

from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import SessionContext, context_for_project
from app.core.db import set_tenant_context
from app.core.errors import AppError, NotFoundError
from app.models.ai_platform import AIDraftRecord, AIExecution
from app.models.identity import User
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.test_case import TestCase, TestCaseVersion, TestCaseVersionStep
from app.schemas.ai_drafts import (
    DraftBatchDetailOut,
    DraftBatchOut,
    DraftCounts,
    DraftDecisionOut,
    DraftRecordOut,
    DraftSkipped,
)
from app.services import custom_field_service, requirement_service, test_case_service
from app.services.ai import knowledge
from app.services.ai.caller import from_context

_LIST_LIMIT = 100


def _visible(db: Session, ctx: SessionContext):
    """A select of visible project ids, or None for every project."""
    return knowledge._visible_projects(from_context(ctx))


def _names(db: Session, ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.name).where(User.id.in_(ids))).tuples().all())


def _batch_out(
    execution: AIExecution,
    counts: DraftCounts,
    project_names: dict[UUID, str],
    names: dict[UUID, str],
) -> DraftBatchOut:
    result = execution.result or {}
    assert execution.project_id is not None
    return DraftBatchOut(
        execution_id=execution.id,
        agent_key=execution.agent_key,
        capability=execution.capability,
        status=execution.status,
        project_id=execution.project_id,
        project_name=project_names.get(execution.project_id),
        source_title=result.get("source_title"),
        started_by_name=names.get(execution.initiated_by),
        created_at=execution.created_at,
        finished_at=execution.finished_at,
        counts=counts,
    )


def list_batches(
    db: Session,
    ctx: SessionContext,
    *,
    status: str = "pending",
    project_id: UUID | None = None,
) -> list[DraftBatchOut]:
    """Runs that created drafts, newest first; `pending` keeps those with drafts left to
    decide."""
    set_tenant_context(db, str(ctx.tenant_id))
    query = select(
        AIDraftRecord.execution_id,
        AIDraftRecord.entity_type,
        AIDraftRecord.status,
        func.count(AIDraftRecord.id),
    ).where(AIDraftRecord.tenant_id == ctx.tenant_id)
    visible = _visible(db, ctx)
    if visible is not None:
        query = query.where(AIDraftRecord.project_id.in_(visible))
    if project_id is not None:
        query = query.where(AIDraftRecord.project_id == project_id)
    rows = db.execute(
        query.group_by(AIDraftRecord.execution_id, AIDraftRecord.entity_type, AIDraftRecord.status)
    ).all()
    counts: dict[UUID, DraftCounts] = defaultdict(DraftCounts)
    for execution_id, entity_type, record_status, n in rows:
        c = counts[execution_id]
        if entity_type == "requirement":
            c.requirements += n
        else:
            c.test_cases += n
        setattr(c, record_status, getattr(c, record_status) + n)
    ids = [eid for eid, c in counts.items() if status != "pending" or c.pending]
    if not ids:
        return []
    executions = (
        db.execute(
            select(AIExecution)
            .where(AIExecution.id.in_(ids))
            .order_by(AIExecution.created_at.desc())
            .limit(_LIST_LIMIT)
        )
        .scalars()
        .all()
    )
    project_names = dict(
        db.execute(
            select(Project.id, Project.name).where(
                Project.id.in_({e.project_id for e in executions if e.project_id})
            )
        )
        .tuples()
        .all()
    )
    names = _names(db, {e.initiated_by for e in executions})
    return [_batch_out(e, counts[e.id], project_names, names) for e in executions]


def _get_execution(db: Session, ctx: SessionContext, execution_id: UUID) -> AIExecution:
    set_tenant_context(db, str(ctx.tenant_id))
    execution = db.execute(
        select(AIExecution).where(
            AIExecution.tenant_id == ctx.tenant_id, AIExecution.id == execution_id
        )
    ).scalar_one_or_none()
    if execution is None or execution.project_id is None:
        raise NotFoundError("AI drafts not found")
    visible = _visible(db, ctx)
    if (
        visible is not None
        and not db.execute(
            select(Project.id).where(Project.id == execution.project_id, Project.id.in_(visible))
        ).first()
    ):
        raise NotFoundError("AI drafts not found")
    return execution


def get_batch(db: Session, ctx: SessionContext, execution_id: UUID) -> DraftBatchDetailOut:
    execution = _get_execution(db, ctx, execution_id)
    records = (
        db.execute(
            select(AIDraftRecord)
            .where(AIDraftRecord.execution_id == execution.id)
            .order_by(AIDraftRecord.created_at, AIDraftRecord.id)
        )
        .scalars()
        .all()
    )
    req_ids = [r.entity_id for r in records if r.entity_type == "requirement"]
    case_ids = [r.entity_id for r in records if r.entity_type == "test_case"]
    requirements = {
        r.id: r
        for r in db.execute(select(Requirement).where(Requirement.id.in_(req_ids))).scalars()
    }
    cases = {
        c.id: c for c in db.execute(select(TestCase).where(TestCase.id.in_(case_ids))).scalars()
    }
    versions = {
        v.id: v
        for v in db.execute(
            select(TestCaseVersion).where(
                TestCaseVersion.id.in_({c.current_version_id for c in cases.values()})
            )
        ).scalars()
    }
    step_counts = dict(
        db.execute(
            select(TestCaseVersionStep.test_case_version_id, func.count(TestCaseVersionStep.id))
            .where(TestCaseVersionStep.test_case_version_id.in_(list(versions)))
            .group_by(TestCaseVersionStep.test_case_version_id)
        )
        .tuples()
        .all()
    )
    scenario = custom_field_service.get_values_for_owners(
        db, ctx.tenant_id, "test_case", list(cases)
    )
    names = _names(db, {r.decided_by for r in records if r.decided_by})

    def out(record: AIDraftRecord) -> DraftRecordOut:
        display_id = None
        record_status = "deleted"
        missing: list[str] = []
        scenario_type = None
        if record.entity_type == "requirement":
            req = requirements.get(record.entity_id)
            if req is not None:
                display_id, record_status = req.display_id, req.status
        else:
            case = cases.get(record.entity_id)
            if case is not None:
                display_id, record_status = case.display_id, case.status
                version = versions.get(case.current_version_id) if case.current_version_id else None
                if version is not None:
                    missing = list(
                        test_case_service.missing_for_review(
                            case, version, step_counts.get(version.id, 0)
                        ).values()
                    )
                value = scenario.get(case.id, {}).get(custom_field_service.SCENARIO_TYPE_KEY)
                scenario_type = str(value) if value else None
        return DraftRecordOut(
            id=record.id,
            entity_type=record.entity_type,  # type: ignore[arg-type]
            entity_id=record.entity_id,
            display_id=display_id,
            title=record.title,
            record_status=record_status,
            review_status=record.status,  # type: ignore[arg-type]
            source_ref=record.source_ref,
            citation=record.citation,
            findings=record.findings,
            duplicates=record.duplicates,
            meta=record.meta,
            scenario_type=scenario_type,
            missing_for_review=missing,
            decided_by_name=names.get(record.decided_by) if record.decided_by else None,
            decided_at=record.decided_at,
            can_discard=record.status != "discarded" and record_status == "draft",
        )

    by_id = {r.id: out(r) for r in records}
    top: list[DraftRecordOut] = []
    for record in records:
        item = by_id[record.id]
        parent = by_id.get(record.parent_id) if record.parent_id else None
        if parent is not None:
            parent.children.append(item)
        else:
            top.append(item)

    project_names = dict(
        db.execute(select(Project.id, Project.name).where(Project.id == execution.project_id))
        .tuples()
        .all()
    )
    counts = DraftCounts()
    for r in records:
        if r.entity_type == "requirement":
            counts.requirements += 1
        else:
            counts.test_cases += 1
        setattr(counts, r.status, getattr(counts, r.status) + 1)
    base = _batch_out(execution, counts, project_names, _names(db, {execution.initiated_by}))
    warnings = list((execution.result or {}).get("warnings", []))
    return DraftBatchDetailOut(**base.model_dump(), warnings=warnings, records=top)


# --- decisions -----------------------------------------------------------------------------


class _Skip(Exception):  # noqa: N818 -- control flow
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _audit(db: Session, ctx: SessionContext, action: str, record: AIDraftRecord) -> None:
    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action=action,
        entity_type=record.entity_type,
        entity_id=record.entity_id,
        metadata={"draft_record_id": str(record.id), "execution_id": str(record.execution_id)},
    )


def _entity_status(db: Session, record: AIDraftRecord) -> str | None:
    model = Requirement if record.entity_type == "requirement" else TestCase
    return db.execute(select(model.status).where(model.id == record.entity_id)).scalar_one_or_none()


def _keep(db: Session, ctx: SessionContext, record: AIDraftRecord) -> None:
    effective = context_for_project(db, ctx, record.project_id)
    if "record.contribute" not in effective.permissions:
        raise _Skip("You cannot work on records in this project")
    if record.status == "discarded":
        raise _Skip("Already discarded")
    if record.status == "kept":
        return
    record.status = "kept"
    record.decided_by = ctx.user_id
    record.decided_at = datetime.now(UTC)
    _audit(db, ctx, "ai.draft.kept", record)
    db.commit()


def _discard(db: Session, ctx: SessionContext, record: AIDraftRecord) -> None:
    if record.status == "discarded":
        return
    effective = context_for_project(db, ctx, record.project_id)
    status = _entity_status(db, record)
    if status is not None and status != "draft":
        raise _Skip("It is no longer a draft; manage it from its own page")
    if status is not None:
        try:
            if record.entity_type == "requirement":
                if "requirement.manage" not in effective.permissions:
                    raise _Skip("Missing permission: requirement.manage")
                requirement_service.delete_requirement(
                    db, ctx.tenant_id, effective.role_code, ctx.user_id, record.entity_id
                )
            else:
                test_case_service.delete_test_case(
                    db,
                    ctx.tenant_id,
                    effective.role_code,
                    ctx.user_id,
                    record.entity_id,
                    can_delete="testcase.delete" in effective.permissions,
                )
        except AppError as exc:
            db.rollback()
            raise _Skip(exc.message) from exc
        set_tenant_context(db, str(ctx.tenant_id))
        db.refresh(record)
    record.status = "discarded"
    record.decided_by = ctx.user_id
    record.decided_at = datetime.now(UTC)
    _audit(db, ctx, "ai.draft.discarded", record)
    db.commit()


def decide(
    db: Session, ctx: SessionContext, record_ids: list[UUID], decision: str
) -> DraftDecisionOut:
    set_tenant_context(db, str(ctx.tenant_id))
    query = select(AIDraftRecord).where(
        AIDraftRecord.tenant_id == ctx.tenant_id, AIDraftRecord.id.in_(record_ids)
    )
    visible = _visible(db, ctx)
    if visible is not None:
        query = query.where(AIDraftRecord.project_id.in_(visible))
    found = {r.id: r for r in db.execute(query).scalars()}
    archived = set(
        db.execute(
            select(Project.id).where(
                Project.id.in_({r.project_id for r in found.values()}),
                Project.archived_at.is_not(None),
            )
        ).scalars()
    )
    decided: list[UUID] = []
    skipped: list[DraftSkipped] = []
    queue = list(dict.fromkeys(record_ids))
    seen: set[UUID] = set()
    while queue:
        record_id = queue.pop(0)
        if record_id in seen:
            continue
        seen.add(record_id)
        set_tenant_context(db, str(ctx.tenant_id))
        record = (
            found.get(record_id)
            or db.execute(query.where(AIDraftRecord.id == record_id).limit(1)).scalar_one_or_none()
        )
        if record is None:
            skipped.append(DraftSkipped(id=record_id, reason="Not found"))
            continue
        if record.project_id in archived:
            skipped.append(DraftSkipped(id=record_id, reason="The project is archived"))
            continue
        try:
            if decision == "keep":
                _keep(db, ctx, record)
            else:
                _discard(db, ctx, record)
                if record.entity_type == "requirement":
                    # Its pending test cases go with it.
                    set_tenant_context(db, str(ctx.tenant_id))
                    children = db.execute(
                        select(AIDraftRecord.id).where(
                            AIDraftRecord.parent_id == record.id,
                            AIDraftRecord.status == "pending",
                        )
                    ).scalars()
                    queue.extend(c for c in children if c not in seen)
                    found_children = db.execute(
                        select(AIDraftRecord).where(AIDraftRecord.parent_id == record.id)
                    ).scalars()
                    found.update({c.id: c for c in found_children})
        except _Skip as skip:
            set_tenant_context(db, str(ctx.tenant_id))
            skipped.append(DraftSkipped(id=record_id, reason=skip.reason))
            continue
        decided.append(record_id)
    set_tenant_context(db, str(ctx.tenant_id))
    return DraftDecisionOut(decided=decided, skipped=skipped)
