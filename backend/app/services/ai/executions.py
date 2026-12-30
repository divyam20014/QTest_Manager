"""AI executions (ADR-229): starting, running, following and cancelling AI runs.

Lifecycle: a request is checked and stored as a `queued` execution with a
background job (`job_type = ai_execution`). The worker's AI lane runs it one at a
time: `running`, then `completed`, `completed_with_warnings`,
`partially_completed` (a later step failed but earlier work was kept), `failed`
or `cancelled`. A run left in the queue too long becomes `expired`.

Checks happen twice: when the request is made (so the user gets an immediate,
clear refusal) and again when the worker starts the run (a user may have lost a
permission, or AI may have been switched off, while it waited).
"""

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.ai.base import AIProviderError
from app.core.ai.registry import get_provider
from app.core.audit import record_audit_event
from app.core.auth import SessionContext, context_for_project
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.logging import logger
from app.core.project_access import access_for_project, permissions_of_role, tier_of
from app.models.ai_platform import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    AIAgentVersion,
    AIApproval,
    AIDraftRecord,
    AIExecution,
    AIExecutionStep,
    AIFeedback,
    AIReportSchedule,
)
from app.models.background_job import BackgroundJob
from app.models.identity import Role, User
from app.models.tenant import Tenant
from app.schemas.ai_platform import (
    ExecutionDetailOut,
    ExecutionOut,
    ExecutionStepOut,
    FeedbackOut,
)
from app.services import (
    defect_service,
    job_service,
    plan_limits,
    project_service,
    requirement_service,
    test_case_service,
)
from app.services.ai import capabilities, registry, tools
from app.services.ai.model_choice import model_for
from app.services.ai.runtime import CONTINUE, Actor, RunContext, RunStopped

JOB_TYPE = "ai_execution"


def validate_registry() -> None:
    """Start-up check (API and worker): agent files parse and name only existing
    capability handlers and tools (ADR-229)."""
    registry.validate_against_code(registry.load_definitions(), capabilities.HANDLERS, tools.TOOLS)


RUN_PERMISSION = "ai.agent.run"
MANAGE_PERMISSION = "ai.agent.manage"
_STOPPED_MESSAGE = "The worker stopped while running this AI task. Please run it again."
_UNEXPECTED_MESSAGE = "The AI task failed due to an unexpected error. Contact support with its id."


# --- request time ----------------------------------------------------------------------------


def _tenant(db: Session, tenant_id: UUID) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFoundError("Tenant not found")
    return tenant


def require_ai_enabled(tenant: Tenant) -> None:
    if not tenant.ai_enabled:
        raise ConflictError("AI is not enabled for this tenant")


def _resolve_target(
    db: Session, ctx: SessionContext, target_type: str, target_id: UUID | None
) -> UUID | None:
    """Checks the user can see the target (the same view rule as its own page) and
    returns its project. Raises NotFound/Forbidden like that page would."""
    if target_type == "none":
        return None
    if target_id is None:
        raise ConflictError(f"This AI task needs a {target_type.replace('_', ' ')}")
    who = (db, ctx.tenant_id, ctx.role_code, ctx.user_id, target_id)
    if target_type == "requirement":
        return requirement_service.get_requirement(*who).project_id
    if target_type == "test_case":
        return test_case_service.get_test_case(*who).project_id
    if target_type == "defect":
        return defect_service.get_defect(*who).project_id
    if target_type == "project":
        return project_service.get_project(*who).id
    raise ConflictError(f"Unknown target type '{target_type}'")


def input_hash(capability: str, target_id: UUID | None, data: dict) -> str:
    canonical = json.dumps(
        {"capability": capability, "target": str(target_id) if target_id else None, "input": data},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _active_duplicate(
    db: Session, tenant_id: UUID, user_id: UUID, capability: str, digest: str
) -> AIExecution | None:
    return db.execute(
        select(AIExecution).where(
            AIExecution.tenant_id == tenant_id,
            AIExecution.initiated_by == user_id,
            AIExecution.capability == capability,
            AIExecution.input_hash == digest,
            AIExecution.status.in_(ACTIVE_STATUSES),
        )
    ).scalar_one_or_none()


def start_execution(
    db: Session,
    ctx: SessionContext,
    capability: str,
    target_id: UUID | None,
    data: dict[str, Any],
) -> ExecutionOut:
    """Checks the request and queues it. The same user asking for the same thing while
    it is still queued or running gets the existing execution back (`reused`)."""
    set_tenant_context(db, str(ctx.tenant_id))
    agent = registry.agent_for_capability(capability)
    tenant = _tenant(db, ctx.tenant_id)
    require_ai_enabled(tenant)

    version, definition, enabled = registry.resolve_version(db, ctx.tenant_id, agent.key)
    if not enabled:
        raise ConflictError(f"{definition.name} is switched off for your organization")
    try:
        cap = definition.capability(capability)
    except NotFoundError as exc:
        # A pinned older version may not have this capability yet.
        raise ConflictError(
            f"The pinned version of {definition.name} cannot do this. Ask an admin to unpin it."
        ) from exc

    project_id = _resolve_target(db, ctx, cap.target, target_id)
    effective = context_for_project(db, ctx, project_id) if project_id else ctx
    for code in (RUN_PERMISSION, *cap.permissions):
        if code not in effective.permissions:
            raise ForbiddenError(f"Missing permission: {code}")

    precheck = capabilities.PRECHECKS.get(capability)
    if precheck is not None and target_id is not None:
        precheck(db, ctx.tenant_id, effective.role_code, ctx.user_id, target_id)

    digest = input_hash(capability, target_id, data)
    existing = _active_duplicate(db, ctx.tenant_id, ctx.user_id, capability, digest)
    if existing is not None:
        return to_out(db, existing, reused=True)

    plan_limits.enforce_ai_quota(db, ctx.tenant_id)

    execution = AIExecution(
        tenant_id=ctx.tenant_id,
        agent_version_id=version.id,
        agent_key=definition.key,
        capability=capability,
        project_id=project_id,
        target_type=None if cap.target == "none" else cap.target,
        target_id=target_id,
        initiated_by=ctx.user_id,
        status="queued",
        input=data,
        input_hash=digest,
        model=model_for(cap),
        status_changed_at=datetime.now(UTC),
    )
    db.add(execution)
    try:
        db.flush()
    except IntegrityError:
        # A concurrent identical request won the race (uq_ai_executions_active_run).
        db.rollback()
        set_tenant_context(db, str(ctx.tenant_id))
        existing = _active_duplicate(db, ctx.tenant_id, ctx.user_id, capability, digest)
        if existing is None:
            raise
        return to_out(db, existing, reused=True)

    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action="ai.execution.created",
        entity_type="ai_execution",
        entity_id=execution.id,
        metadata={
            "agent": definition.key,
            "agent_version": version.label,
            "capability": capability,
            "target_type": execution.target_type,
            "target_id": str(target_id) if target_id else None,
        },
    )
    job = job_service.enqueue(
        db, ctx.tenant_id, ctx.user_id, JOB_TYPE, {"execution_id": str(execution.id)}
    )  # commits
    set_tenant_context(db, str(ctx.tenant_id))
    execution.job_id = job.id
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    return to_out(db, execution)


# --- reading ----------------------------------------------------------------------------------


def _get(db: Session, ctx: SessionContext, execution_id: UUID) -> AIExecution:
    set_tenant_context(db, str(ctx.tenant_id))
    execution = db.execute(
        select(AIExecution).where(
            AIExecution.tenant_id == ctx.tenant_id, AIExecution.id == execution_id
        )
    ).scalar_one_or_none()
    # Someone else's run reads as not found unless the caller may see every run, or it is
    # a scheduled report sent to them (ADR-234).
    if execution is None or (
        execution.initiated_by != ctx.user_id
        and MANAGE_PERMISSION not in ctx.org_permissions
        and not _report_recipient(db, ctx, execution)
    ):
        raise NotFoundError("AI task not found")
    return execution


def get_visible(db: Session, ctx: SessionContext, execution_id: UUID) -> AIExecution:
    """The run, if the caller may open it (the rule of GET /ai/executions/{id})."""
    return _get(db, ctx, execution_id)


def _report_recipient(db: Session, ctx: SessionContext, execution: AIExecution) -> bool:
    """A scheduled status report may be opened by the schedule's current recipients who can
    see its project (the people its notification went to)."""
    raw = (execution.input or {}).get("schedule_id")
    if execution.capability != "qa_status_report" or not raw or execution.project_id is None:
        return False
    try:
        schedule_id = UUID(str(raw))
    except ValueError:
        return False
    recipients = db.execute(
        select(AIReportSchedule.recipient_ids).where(
            AIReportSchedule.id == schedule_id, AIReportSchedule.tenant_id == ctx.tenant_id
        )
    ).scalar_one_or_none()
    if not recipients or ctx.user_id not in recipients:
        return False
    try:
        project_service.get_project(
            db, ctx.tenant_id, ctx.role_code, ctx.user_id, execution.project_id
        )
    except (NotFoundError, ForbiddenError):
        return False
    return True


def _names(db: Session, user_ids: set[UUID]) -> dict[UUID, str]:
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).all()
    return {uid: name for uid, name in rows}


def to_out(
    db: Session,
    execution: AIExecution,
    *,
    reused: bool = False,
    names: dict[UUID, str] | None = None,
    versions: dict[UUID, AIAgentVersion] | None = None,
) -> ExecutionOut:
    version = (versions or {}).get(execution.agent_version_id) or db.get(
        AIAgentVersion, execution.agent_version_id
    )
    definition = version.definition if version is not None else {}
    cap_name = next(
        (c["name"] for c in definition.get("capabilities", []) if c["key"] == execution.capability),
        execution.capability,
    )
    if names is None:
        names = _names(db, {execution.initiated_by})
    return ExecutionOut(
        id=execution.id,
        agent_key=execution.agent_key,
        agent_name=definition.get("name", execution.agent_key),
        agent_version=version.label if version is not None else "?",
        capability=execution.capability,
        capability_name=cap_name,
        status=execution.status,  # type: ignore[arg-type]
        progress=execution.progress,
        project_id=execution.project_id,
        target_type=execution.target_type,
        target_id=execution.target_id,
        initiated_by=execution.initiated_by,
        initiated_by_name=names.get(execution.initiated_by),
        model=execution.model,
        error=execution.error,
        result=execution.result,
        cancel_requested=execution.cancel_requested,
        created_at=execution.created_at,
        started_at=execution.started_at,
        finished_at=execution.finished_at,
        reused=reused,
    )


def get_execution(db: Session, ctx: SessionContext, execution_id: UUID) -> ExecutionDetailOut:
    execution = _get(db, ctx, execution_id)
    steps = (
        db.execute(
            select(AIExecutionStep)
            .where(AIExecutionStep.execution_id == execution.id)
            .order_by(AIExecutionStep.seq)
        )
        .scalars()
        .all()
    )
    base = to_out(db, execution)
    mine = db.execute(
        select(AIFeedback).where(
            AIFeedback.tenant_id == ctx.tenant_id,
            AIFeedback.execution_id == execution.id,
            AIFeedback.user_id == ctx.user_id,
        )
    ).scalar_one_or_none()
    return ExecutionDetailOut(
        **base.model_dump(),
        input=execution.input,
        my_feedback=(
            FeedbackOut(
                rating=mine.rating,  # type: ignore[arg-type]
                reason=mine.reason,  # type: ignore[arg-type]
                comment=mine.comment,
                updated_at=mine.updated_at,
            )
            if mine is not None
            else None
        ),
        steps=[
            ExecutionStepOut(
                seq=s.seq,
                kind=s.kind,
                name=s.name,
                status=s.status,
                model=s.model,
                prompt_version=s.prompt_version,
                prompt_tokens=s.prompt_tokens,
                completion_tokens=s.completion_tokens,
                duration_ms=s.duration_ms,
                detail=s.detail,
                error=s.error,
                created_at=s.created_at,
            )
            for s in steps
        ],
    )


def list_executions(
    db: Session,
    ctx: SessionContext,
    *,
    scope: str = "mine",
    status: str | None = None,
    agent_key: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[ExecutionOut], int]:
    """`scope=all` (every run in the organization) needs ai.agent.manage."""
    set_tenant_context(db, str(ctx.tenant_id))
    conditions = [AIExecution.tenant_id == ctx.tenant_id]
    if scope == "all":
        if MANAGE_PERMISSION not in ctx.org_permissions:
            raise ForbiddenError(f"Missing permission: {MANAGE_PERMISSION}")
    else:
        conditions.append(AIExecution.initiated_by == ctx.user_id)
    if status == "active":
        conditions.append(AIExecution.status.in_(ACTIVE_STATUSES))
    elif status:
        conditions.append(AIExecution.status == status)
    if agent_key:
        conditions.append(AIExecution.agent_key == agent_key)
    total = db.execute(select(func.count(AIExecution.id)).where(*conditions)).scalar_one()
    rows = (
        db.execute(
            select(AIExecution)
            .where(*conditions)
            .order_by(AIExecution.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    names = _names(db, {r.initiated_by for r in rows})
    version_ids = {r.agent_version_id for r in rows}
    versions = (
        {
            v.id: v
            for v in db.execute(select(AIAgentVersion).where(AIAgentVersion.id.in_(version_ids)))
            .scalars()
            .all()
        }
        if version_ids
        else {}
    )
    items = [to_out(db, r, names=names, versions=versions) for r in rows]
    # Lists stay light: results can be large, and the detail endpoint has them.
    for item in items:
        item.result = None
    return items, total


# --- cancelling --------------------------------------------------------------------------------


def cancel_execution(db: Session, ctx: SessionContext, execution_id: UUID) -> ExecutionOut:
    """A queued run is cancelled at once. A running one stops at its next step (a model
    call already under way finishes first). Finished runs cannot be cancelled."""
    execution = _get(db, ctx, execution_id)
    if execution.status in TERMINAL_STATUSES:
        raise ConflictError("This AI task has already finished")
    now = datetime.now(UTC)
    execution.cancel_requested = True
    if execution.status in ("created", "queued"):
        execution.status = "cancelled"
        execution.error = "Cancelled by the user"
        execution.finished_at = now
        if execution.job_id is not None:
            db.execute(
                update(BackgroundJob)
                .where(BackgroundJob.id == execution.job_id, BackgroundJob.status == "queued")
                .values(status="failed", error="Cancelled", finished_at=now)
            )
    else:
        execution.progress = "Cancelling after the current step"
    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action="ai.execution.cancel_requested",
        entity_type="ai_execution",
        entity_id=execution.id,
        metadata={"status": execution.status, "capability": execution.capability},
    )
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    return to_out(db, execution)


# --- worker ------------------------------------------------------------------------------------


def _actor(db: Session, execution: AIExecution) -> Actor:
    """The initiating user's role and permissions now, on the run's project."""
    row = db.execute(
        select(User.role_id, User.is_active, Role.code)
        .join(Role, Role.id == User.role_id)
        .where(User.id == execution.initiated_by, User.tenant_id == execution.tenant_id)
    ).first()
    if row is None or not row.is_active:
        raise ForbiddenError("The user who started this AI task is no longer active")
    org_permissions = permissions_of_role(db, row.role_id)
    org_tier = tier_of(row.code, org_permissions)
    role_code, permissions = org_tier, org_permissions
    if execution.project_id is not None:
        role_code, permissions = access_for_project(
            db, execution.initiated_by, org_tier, org_permissions, execution.project_id
        )
    return Actor(
        tenant_id=execution.tenant_id,
        user_id=execution.initiated_by,
        role_code=role_code,
        permissions=set(permissions),
    )


def _finish(
    db: Session,
    execution: AIExecution,
    status: str,
    *,
    result: dict | None = None,
    error: str | None = None,
) -> None:
    set_tenant_context(db, str(execution.tenant_id))
    execution.status = status
    execution.result = result
    execution.error = error
    execution.progress = None
    execution.finished_at = datetime.now(UTC)
    record_audit_event(
        db,
        tenant_id=execution.tenant_id,
        user_id=execution.initiated_by,
        action="ai.execution.finished",
        entity_type="ai_execution",
        entity_id=execution.id,
        metadata={"status": status, "capability": execution.capability},
    )
    hook = capabilities.FINISH_HOOKS.get(execution.capability)
    if hook is not None and result is not None:
        try:
            with db.begin_nested():
                hook(db, execution)
        except Exception:  # noqa: BLE001 -- a failed notification must not lose the result
            logger.exception("ai finish hook failed execution_id=%s", execution.id)
    db.commit()


def _with_warnings(ctx: RunContext | None) -> dict | None:
    """The partial result to keep when a run stops early, with the turn's warnings."""
    if ctx is None or not ctx.partial:
        return None
    if not ctx.warnings:
        return ctx.partial
    return {**ctx.partial, "warnings": [*ctx.partial.get("warnings", []), *ctx.warnings]}


def _requeue(db: Session, execution: AIExecution, state: dict) -> None:
    """ADR-231: the handler used its turn and is not finished. Its state is saved as the
    result so far, and the run goes to the back of the AI queue with a new job."""
    set_tenant_context(db, str(execution.tenant_id))
    execution.status = "queued"
    execution.result = state
    execution.progress = "Waiting for its next turn"
    execution.status_changed_at = datetime.now(UTC)
    job = job_service.enqueue(
        db,
        execution.tenant_id,
        execution.initiated_by,
        JOB_TYPE,
        {"execution_id": str(execution.id)},
    )  # commits
    set_tenant_context(db, str(execution.tenant_id))
    execution.job_id = job.id
    db.commit()


def run_execution(db: Session, job: BackgroundJob) -> dict:
    """The worker's entry point for one `ai_execution` job. Never raises for a failed
    run: the outcome is recorded on the execution, and the job just points at it."""
    execution_id = UUID(job.payload["execution_id"])
    tenant_key = str(job.tenant_id)  # read once: a rollback expires the job's attributes
    set_tenant_context(db, tenant_key)
    execution = db.execute(
        select(AIExecution).where(
            AIExecution.id == execution_id, AIExecution.tenant_id == job.tenant_id
        )
    ).scalar_one_or_none()
    if execution is None:
        return {"execution_id": str(execution_id), "status": "missing"}
    if execution.status != "queued":
        # Cancelled or expired while it waited.
        return {"execution_id": str(execution_id), "status": execution.status}

    settings = get_settings()
    now = datetime.now(UTC)
    first_turn = execution.started_at is None
    if not first_turn and execution.started_at is not None:
        # ADR-231: a workflow's later turn. The whole run is capped, queue waits included.
        limit = timedelta(hours=settings.ai_workflow_max_hours)
        if now - execution.started_at > limit:
            message = f"The run passed its {settings.ai_workflow_max_hours:g}-hour time limit"
            partial = execution.result
            _finish(
                db,
                execution,
                "partially_completed" if partial else "failed",
                result=partial,
                error=message,
            )
            return {"execution_id": str(execution_id), "status": execution.status}
    execution.status = "running"
    if first_turn:
        execution.started_at = now
    execution.status_changed_at = now
    execution.progress = "Starting" if first_turn else "Continuing"
    db.commit()
    set_tenant_context(db, str(job.tenant_id))

    ctx: RunContext | None = None
    try:
        tenant = _tenant(db, execution.tenant_id)
        require_ai_enabled(tenant)
        version = db.get(AIAgentVersion, execution.agent_version_id)
        if version is None:
            raise NotFoundError("Agent version not found")
        definition = registry.definition_from_version(version)
        setting = registry.tenant_setting(db, execution.tenant_id, definition.key)
        if setting is not None and not setting.enabled:
            raise ConflictError(f"{definition.name} was switched off for your organization")
        cap = definition.capability(execution.capability)
        actor = _actor(db, execution)
        for code in (RUN_PERMISSION, *cap.permissions):
            if code not in actor.permissions:
                raise ForbiddenError(f"Missing permission: {code}")
        ctx = RunContext(
            db=db,
            execution=execution,
            agent=definition,
            capability=cap,
            actor=actor,
            provider=get_provider(tenant.ai_provider),
            deadline=time.monotonic() + settings.ai_execution_timeout_seconds,
            usage_action=capabilities.USAGE_ACTIONS.get(cap.key, cap.key),
        )
        status, result = capabilities.HANDLERS[cap.key](ctx)
        if status == CONTINUE:
            _requeue(db, execution, result)
            return {"execution_id": str(execution_id), "status": "queued"}
        if ctx.warnings:
            result = {**result, "warnings": [*result.get("warnings", []), *ctx.warnings]}
        _finish(db, execution, status, result=result)
    except RunStopped as stop:
        db.rollback()
        set_tenant_context(db, tenant_key)
        partial = _with_warnings(ctx)
        if stop.status == "cancelled":
            _finish(db, execution, "cancelled", result=partial, error=stop.message)
        else:
            _finish(
                db,
                execution,
                "partially_completed" if partial else "failed",
                result=partial,
                error=stop.message,
            )
    except (AIProviderError, AppError) as exc:
        db.rollback()
        set_tenant_context(db, tenant_key)
        message = exc.message if isinstance(exc, AppError) else str(exc)
        partial = _with_warnings(ctx)
        if partial and partial.get("items"):
            _finish(db, execution, "partially_completed", result=partial, error=message)
        else:
            _finish(db, execution, "failed", error=message)
    except Exception:  # noqa: BLE001 -- a run must never crash the worker
        db.rollback()
        set_tenant_context(db, tenant_key)
        logger.exception("ai execution failed execution_id=%s", execution_id)
        _finish(db, execution, "failed", error=_UNEXPECTED_MESSAGE)
    return {"execution_id": str(execution_id), "status": execution.status}


# --- sweeps ------------------------------------------------------------------------------------


def _tenant_ids(db: Session) -> list[UUID]:
    return list(db.execute(select(Tenant.id)).scalars().all())


def sweep_executions(db: Session) -> int:
    """Expires runs left too long in the queue and fails runs whose worker died (still
    `running` well past the time limit). Tenant by tenant, like the other sweeps: the
    tables have row-level security.

    ADR-231: times count from `status_changed_at` (the last queueing or turn start). A
    workflow waiting for its next turn has already started, so the short queue expiry
    does not apply to it; it expires only past the workflow's own limit."""
    settings = get_settings()
    now = datetime.now(UTC)
    queue_cutoff = now - timedelta(minutes=settings.ai_execution_queue_expiry_minutes)
    run_cutoff = now - timedelta(seconds=settings.ai_execution_timeout_seconds + 600)
    workflow_cutoff = now - timedelta(hours=settings.ai_workflow_max_hours, minutes=30)
    changed = func.coalesce(AIExecution.status_changed_at, AIExecution.created_at)
    turn_started = func.coalesce(AIExecution.status_changed_at, AIExecution.started_at)
    touched = 0
    for tenant_id in _tenant_ids(db):
        set_tenant_context(db, str(tenant_id))
        rows = (
            db.execute(
                select(AIExecution)
                .where(
                    AIExecution.tenant_id == tenant_id,
                    or_(
                        and_(
                            AIExecution.status == "queued",
                            AIExecution.started_at.is_(None),
                            changed < queue_cutoff,
                        ),
                        and_(
                            AIExecution.status == "queued",
                            AIExecution.started_at < workflow_cutoff,
                        ),
                        and_(AIExecution.status == "running", turn_started < run_cutoff),
                    ),
                )
                .with_for_update(skip_locked=True)
                .limit(200)
            )
            .scalars()
            .all()
        )
        for execution in rows:
            if execution.status == "queued" and execution.started_at is not None:
                # A workflow between turns, past its whole-run limit: keep what it made.
                execution.status = "partially_completed" if execution.result else "failed"
                execution.error = "The run passed its time limit while waiting for its next turn."
            elif execution.status == "queued":
                execution.status = "expired"
                execution.error = "The AI task waited too long in the queue and was not run."
            if execution.status != "running" and execution.job_id is not None:
                db.execute(
                    update(BackgroundJob)
                    .where(
                        BackgroundJob.id == execution.job_id,
                        BackgroundJob.status == "queued",
                    )
                    .values(status="failed", error="Expired", finished_at=now)
                )
            if execution.status == "running":
                execution.status = "failed"
                execution.error = _STOPPED_MESSAGE
            execution.progress = None
            execution.finished_at = now
        db.commit()
        touched += len(rows)
    return touched


def purge_old_executions(db: Session, batch: int = 200) -> int:
    """Retention: removes finished runs (and, by cascade, their steps) older than
    ai_execution_retention_days. Usage rows keep their counts (execution_id is nulled).
    A run that still has a pending draft or a pending approval is kept until both are
    decided (ADR-234), so review never loses its source."""
    days = get_settings().ai_execution_retention_days
    if days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=days)
    purged = 0
    for tenant_id in _tenant_ids(db):
        set_tenant_context(db, str(tenant_id))
        ids = (
            db.execute(
                select(AIExecution.id)
                .where(
                    AIExecution.tenant_id == tenant_id,
                    AIExecution.status.in_(TERMINAL_STATUSES),
                    AIExecution.finished_at < cutoff,
                    ~select(AIDraftRecord.id)
                    .where(
                        AIDraftRecord.execution_id == AIExecution.id,
                        AIDraftRecord.status == "pending",
                    )
                    .exists(),
                    ~select(AIApproval.id)
                    .where(
                        AIApproval.execution_id == AIExecution.id,
                        AIApproval.status == "pending",
                    )
                    .exists(),
                )
                .limit(batch)
            )
            .scalars()
            .all()
        )
        if ids:
            # Child runs first (parent_id), then the rest; steps go by ON DELETE CASCADE.
            db.execute(
                update(AIExecution).where(AIExecution.parent_id.in_(ids)).values(parent_id=None)
            )
            db.execute(delete(AIExecution).where(AIExecution.id.in_(ids)))
        db.commit()
        purged += len(ids)
    return purged
