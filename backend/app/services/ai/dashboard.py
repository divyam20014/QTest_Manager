"""AI dashboard figures (ADR-233): how the AI platform is being used.

Holders of `ai.agent.manage` see the whole organization; everyone else sees their own runs,
the drafts from their runs and the approvals they asked for. Every figure is a count or a
median over the database; nothing is estimated.
"""

from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import SessionContext
from app.core.db import set_tenant_context
from app.models.ai_platform import AIApproval, AIDraftRecord, AIExecution
from app.schemas.ai_approvals import AIDashboardOut
from app.services.ai import registry

DAYS = 30
MANAGE_PERMISSION = "ai.agent.manage"
_MEDIAN_SAMPLE = 1000


def get_dashboard(db: Session, ctx: SessionContext) -> AIDashboardOut:
    set_tenant_context(db, str(ctx.tenant_id))
    since = datetime.now(UTC) - timedelta(days=DAYS)
    everyone = MANAGE_PERMISSION in ctx.org_permissions

    runs = select(AIExecution).where(
        AIExecution.tenant_id == ctx.tenant_id, AIExecution.created_at >= since
    )
    if not everyone:
        runs = runs.where(AIExecution.initiated_by == ctx.user_id)
    run_ids = runs.with_only_columns(AIExecution.id).scalar_subquery()

    by_status = dict(
        db.execute(
            runs.with_only_columns(AIExecution.status, func.count()).group_by(AIExecution.status)
        )
        .tuples()
        .all()
    )
    names = {key: a.name for key, a in registry.load_definitions().items()}
    by_agent = [
        {"agent": key, "name": names.get(key, key), "runs": n}
        for key, n in db.execute(
            runs.with_only_columns(AIExecution.agent_key, func.count())
            .group_by(AIExecution.agent_key)
            .order_by(func.count().desc())
        ).tuples()
    ]
    durations = [
        (finished - started).total_seconds()
        for started, finished in db.execute(
            runs.with_only_columns(AIExecution.started_at, AIExecution.finished_at)
            .where(AIExecution.started_at.is_not(None), AIExecution.finished_at.is_not(None))
            .order_by(AIExecution.finished_at.desc())
            .limit(_MEDIAN_SAMPLE)
        ).tuples()
        if started is not None and finished is not None
    ]

    drafts = select(AIDraftRecord.status, func.count()).where(
        AIDraftRecord.tenant_id == ctx.tenant_id, AIDraftRecord.execution_id.in_(run_ids)
    )
    draft_counts = dict(db.execute(drafts.group_by(AIDraftRecord.status)).tuples().all())
    kept = draft_counts.get("kept", 0)
    discarded = draft_counts.get("discarded", 0)

    approvals = select(AIApproval.status, func.count()).where(
        AIApproval.tenant_id == ctx.tenant_id, AIApproval.created_at >= since
    )
    if not everyone:
        approvals = approvals.where(AIApproval.requested_by == ctx.user_id)
    approval_counts = dict(db.execute(approvals.group_by(AIApproval.status)).tuples().all())

    return AIDashboardOut(
        days=DAYS,
        scope="organization" if everyone else "mine",
        runs_by_status=by_status,
        runs_by_agent=by_agent,
        median_seconds=round(median(durations), 1) if durations else None,
        drafts_pending=draft_counts.get("pending", 0),
        drafts_kept=kept,
        drafts_discarded=discarded,
        keep_rate=round(kept / (kept + discarded), 3) if kept + discarded else None,
        approvals_by_status=approval_counts,
    )
