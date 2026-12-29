"""AI analytics (ADR-234): how each agent performs in real use, beside its measured baseline.

For holders of `ai.agent.manage`, over the last 7, 30 or 90 days of the organization's runs.
Every figure is a count, a rate or a duration computed in SQL; no prompt, answer, document
text or comment is read. Ratings are counted, never attributed.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.auth import SessionContext
from app.core.db import set_tenant_context
from app.core.errors import ForbiddenError, ValidationAppError
from app.models.ai_platform import (
    AIAgentVersion,
    AIApproval,
    AIDraftRecord,
    AIEvalRun,
    AIExecution,
    AIExecutionStep,
    AIFeedback,
)
from app.schemas.ai_analytics import (
    AIAnalyticsOut,
    AnalyticsBaseline,
    AnalyticsCapabilityRow,
    AnalyticsTotals,
    AnalyticsVersionRow,
)
from app.services.ai import registry

MANAGE_PERMISSION = "ai.agent.manage"
PERIODS = (7, 30, 90)
SUCCEEDED = ("completed", "completed_with_warnings", "partially_completed")
FINISHED = (*SUCCEEDED, "failed")
_SECONDS = func.extract("epoch", AIExecution.finished_at - AIExecution.started_at)


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _has_warnings() -> Any:
    warnings = AIExecution.result["warnings"]
    return and_(
        func.jsonb_typeof(warnings) == "array",
        func.jsonb_array_length(warnings) > 0,
    )


def _percentile(fraction: float) -> Any:
    return func.percentile_cont(fraction).within_group(_SECONDS.asc())


def get_analytics(db: Session, ctx: SessionContext, days: int) -> AIAnalyticsOut:
    if MANAGE_PERMISSION not in ctx.org_permissions:
        raise ForbiddenError("You do not have permission to view AI analytics")
    if days not in PERIODS:
        raise ValidationAppError("days must be 7, 30 or 90")
    set_tenant_context(db, str(ctx.tenant_id))
    since = datetime.now(UTC) - timedelta(days=days)
    in_window = and_(AIExecution.tenant_id == ctx.tenant_id, AIExecution.created_at >= since)
    key = (AIExecution.agent_key, AIExecution.capability)

    runs: dict[tuple[str, str], dict[str, int]] = {}
    for agent, capability, status, n in db.execute(
        select(*key, AIExecution.status, func.count())
        .where(in_window)
        .group_by(*key, AIExecution.status)
    ).tuples():
        runs.setdefault((agent, capability), {})[status] = n

    timing = {
        (agent, capability): (warned, p50, p90)
        for agent, capability, warned, p50, p90 in db.execute(
            select(
                *key,
                func.count().filter(_has_warnings()),
                _percentile(0.5),
                _percentile(0.9),
            )
            .where(in_window, AIExecution.status.in_(FINISHED))
            .group_by(*key)
        ).tuples()
    }

    # Model calls per run: steps are summed per run first (one pass over the organization's
    # model-call steps), then joined to the runs in the window. A join row by row lets the
    # planner loop over every step for every run when statistics are stale.
    per_run = (
        select(
            AIExecutionStep.execution_id.label("execution_id"),
            func.count().label("calls"),
            func.sum(AIExecutionStep.prompt_tokens + AIExecutionStep.completion_tokens).label(
                "tokens"
            ),
        )
        .where(AIExecutionStep.tenant_id == ctx.tenant_id, AIExecutionStep.kind == "model_call")
        .group_by(AIExecutionStep.execution_id)
        .subquery()
    )
    calls = {
        (agent, capability): (int(n or 0), int(tokens or 0))
        for agent, capability, n, tokens in db.execute(
            select(*key, func.sum(per_run.c.calls), func.sum(per_run.c.tokens))
            .join(per_run, per_run.c.execution_id == AIExecution.id)
            .where(in_window)
            .group_by(*key)
        ).tuples()
    }

    ratings: dict[tuple[str, str], dict[str, int]] = {}
    reasons: dict[tuple[str, str], dict[str, int]] = {}
    feedback_window = and_(AIFeedback.tenant_id == ctx.tenant_id, AIFeedback.created_at >= since)
    for agent, capability, rating, reason, n in db.execute(
        select(
            AIFeedback.agent_key,
            AIFeedback.capability,
            AIFeedback.rating,
            AIFeedback.reason,
            func.count(),
        )
        .where(feedback_window)
        .group_by(AIFeedback.agent_key, AIFeedback.capability, AIFeedback.rating, AIFeedback.reason)
    ).tuples():
        ratings.setdefault((agent, capability), {}).setdefault(rating, 0)
        ratings[(agent, capability)][rating] += n
        if reason:
            reasons.setdefault((agent, capability), {})[reason] = n

    drafts: dict[tuple[str, str], dict[str, int]] = {}
    for agent, capability, status, n in db.execute(
        select(*key, AIDraftRecord.status, func.count())
        .join(AIDraftRecord, AIDraftRecord.execution_id == AIExecution.id)
        .where(in_window)
        .group_by(*key, AIDraftRecord.status)
    ).tuples():
        drafts.setdefault((agent, capability), {})[status] = n

    approvals: dict[tuple[str, str], dict[str, int]] = {}
    for agent, capability, status, n in db.execute(
        select(*key, AIApproval.status, func.count())
        .join(AIApproval, AIApproval.execution_id == AIExecution.id)
        .where(in_window)
        .group_by(*key, AIApproval.status)
    ).tuples():
        approvals.setdefault((agent, capability), {})[status] = n

    definitions = registry.load_definitions()
    baselines = _baselines(db)
    rows = []
    for pair in sorted(set(runs) | set(ratings), key=lambda p: (p[0], p[1])):
        agent, capability = pair
        by_status = runs.get(pair, {})
        finished = sum(by_status.get(s, 0) for s in FINISHED)
        succeeded = sum(by_status.get(s, 0) for s in SUCCEEDED)
        total = sum(by_status.values())
        warned, p50, p90 = timing.get(pair, (0, None, None))
        n_calls, tokens = calls.get(pair, (0, 0))
        rated = ratings.get(pair, {})
        helpful, unhelpful = rated.get("helpful", 0), rated.get("not_helpful", 0)
        draft = drafts.get(pair, {})
        approval = approvals.get(pair, {})
        definition = definitions.get(agent)
        cap_name = (
            next((c.name for c in definition.capabilities if c.key == capability), capability)
            if definition
            else capability
        )
        rows.append(
            AnalyticsCapabilityRow(
                agent=agent,
                agent_name=definition.name if definition else agent,
                capability=capability,
                capability_name=cap_name,
                runs=total,
                runs_by_status=by_status,
                success_rate=_rate(succeeded, finished),
                with_warnings=warned,
                median_seconds=round(p50, 1) if p50 is not None else None,
                p90_seconds=round(p90, 1) if p90 is not None else None,
                model_calls_per_run=round(n_calls / total, 2) if total else None,
                tokens_per_run=round(tokens / total) if total else None,
                helpful=helpful,
                not_helpful=unhelpful,
                helpful_rate=_rate(helpful, helpful + unhelpful),
                top_reasons=sorted(reasons.get(pair, {}), key=lambda r: -reasons[pair][r])[:3],
                drafts_kept=draft.get("kept", 0),
                drafts_discarded=draft.get("discarded", 0),
                keep_rate=_rate(
                    draft.get("kept", 0), draft.get("kept", 0) + draft.get("discarded", 0)
                ),
                approvals_applied=approval.get("applied", 0),
                approvals_rejected=approval.get("rejected", 0),
                apply_rate=_rate(
                    approval.get("applied", 0),
                    approval.get("applied", 0) + approval.get("rejected", 0),
                ),
                baseline=baselines.get(capability),
            )
        )

    return AIAnalyticsOut(
        days=days,
        totals=_totals(rows),
        capabilities=rows,
        versions=_versions(db, ctx, since, definitions),
        baselines_without_use=[
            b for cap, b in sorted(baselines.items()) if cap not in {r.capability for r in rows}
        ],
    )


def _totals(rows: list[AnalyticsCapabilityRow]) -> AnalyticsTotals:
    runs = sum(r.runs for r in rows)
    finished = sum(sum(r.runs_by_status.get(s, 0) for s in FINISHED) for r in rows)
    succeeded = sum(sum(r.runs_by_status.get(s, 0) for s in SUCCEEDED) for r in rows)
    helpful = sum(r.helpful for r in rows)
    unhelpful = sum(r.not_helpful for r in rows)
    return AnalyticsTotals(
        runs=runs,
        success_rate=_rate(succeeded, finished),
        helpful=helpful,
        not_helpful=unhelpful,
        helpful_rate=_rate(helpful, helpful + unhelpful),
    )


def _versions(
    db: Session, ctx: SessionContext, since: datetime, definitions: dict
) -> list[AnalyticsVersionRow]:
    succeeded = func.count().filter(AIExecution.status.in_(SUCCEEDED))
    finished = func.count().filter(AIExecution.status.in_(FINISHED))
    rows = db.execute(
        select(
            AIExecution.agent_key,
            AIAgentVersion.version,
            AIAgentVersion.content_hash,
            func.count(),
            succeeded,
            finished,
            func.percentile_cont(0.5)
            .within_group(_SECONDS.asc())
            .filter(AIExecution.status.in_(FINISHED)),
            func.min(AIExecution.created_at),
            func.max(AIExecution.created_at),
        )
        .join(AIAgentVersion, AIAgentVersion.id == AIExecution.agent_version_id)
        .where(AIExecution.tenant_id == ctx.tenant_id, AIExecution.created_at >= since)
        .group_by(AIExecution.agent_key, AIAgentVersion.version, AIAgentVersion.content_hash)
        .order_by(AIExecution.agent_key, func.min(AIExecution.created_at))
    ).tuples()
    helpful_rate = {
        (agent, label): (helpful, total)
        for agent, label, helpful, total in db.execute(
            select(
                AIFeedback.agent_key,
                AIFeedback.agent_version,
                func.count().filter(AIFeedback.rating == "helpful"),
                func.count(),
            )
            .where(AIFeedback.tenant_id == ctx.tenant_id, AIFeedback.created_at >= since)
            .group_by(AIFeedback.agent_key, AIFeedback.agent_version)
        ).tuples()
    }
    out = []
    for agent, version, content_hash, runs, ok, done, p50, first, last in rows:
        label = f"{version}+{content_hash[:8]}"
        helpful, rated = helpful_rate.get((agent, label), (0, 0))
        definition = definitions.get(agent)
        out.append(
            AnalyticsVersionRow(
                agent=agent,
                agent_name=definition.name if definition else agent,
                version=label,
                runs=runs,
                success_rate=_rate(ok, done),
                median_seconds=round(p50, 1) if p50 is not None else None,
                helpful_rate=_rate(helpful, rated),
                ratings=rated,
                first_run_at=first,
                last_run_at=last,
            )
        )
    return out


def _baselines(db: Session) -> dict[str, AnalyticsBaseline]:
    """The latest evaluation run per capability (global: fixture data, no tenant)."""
    latest = (
        select(AIEvalRun)
        .distinct(AIEvalRun.capability)
        .order_by(AIEvalRun.capability, AIEvalRun.run_at.desc())
    )
    return {
        run.capability: AnalyticsBaseline(
            suite=run.suite,
            agent=run.agent_key,
            capability=run.capability,
            agent_version=run.agent_version,
            model=run.model,
            cases=run.cases,
            metrics=run.metrics,
            run_at=run.run_at,
            note=run.note,
        )
        for run in db.execute(latest).scalars()
    }
