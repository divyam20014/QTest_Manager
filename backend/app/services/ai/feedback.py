"""Feedback on AI results (ADR-234): one helpful / not helpful rating per person and run.

Anyone who can open a finished run may rate it. The agent, version, capability and project
are copied from the run, so the figures in AI analytics survive run retention. Audit events
carry the rating and reason, never the comment.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import SessionContext
from app.core.db import set_tenant_context
from app.core.errors import ConflictError, ValidationAppError
from app.models.ai_platform import AIAgentVersion, AIExecution, AIFeedback
from app.schemas.ai_platform import FeedbackIn, FeedbackOut
from app.services.ai import executions

RATABLE_STATUSES = ("completed", "completed_with_warnings", "partially_completed", "failed")


def to_out(row: AIFeedback) -> FeedbackOut:
    return FeedbackOut(
        rating=row.rating,  # type: ignore[arg-type]
        reason=row.reason,  # type: ignore[arg-type]
        comment=row.comment,
        updated_at=row.updated_at,
    )


def _own(db: Session, ctx: SessionContext, execution_id: UUID) -> AIFeedback | None:
    return db.execute(
        select(AIFeedback).where(
            AIFeedback.tenant_id == ctx.tenant_id,
            AIFeedback.execution_id == execution_id,
            AIFeedback.user_id == ctx.user_id,
        )
    ).scalar_one_or_none()


def set_feedback(
    db: Session, ctx: SessionContext, execution_id: UUID, data: FeedbackIn
) -> FeedbackOut:
    execution = executions.get_visible(db, ctx, execution_id)
    if execution.status not in RATABLE_STATUSES:
        raise ConflictError("Only a finished AI task can be rated")
    if data.reason is not None and data.rating != "not_helpful":
        raise ValidationAppError("A reason is given only with 'not helpful'")
    comment = (data.comment or "").strip() or None
    row = _own(db, ctx, execution_id)
    if row is None:
        row = AIFeedback(
            tenant_id=ctx.tenant_id,
            execution_id=execution.id,
            agent_key=execution.agent_key,
            agent_version=_version_label(db, execution),
            capability=execution.capability,
            project_id=execution.project_id,
            user_id=ctx.user_id,
        )
        db.add(row)
    row.rating = data.rating
    row.reason = data.reason
    row.comment = comment
    _audit(db, ctx, execution, "ai.feedback.recorded", data.rating, data.reason)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    db.refresh(row)
    return to_out(row)


def delete_feedback(db: Session, ctx: SessionContext, execution_id: UUID) -> None:
    execution = executions.get_visible(db, ctx, execution_id)
    row = _own(db, ctx, execution_id)
    if row is None:
        return
    db.delete(row)
    _audit(db, ctx, execution, "ai.feedback.removed", None, None)
    db.commit()


def _version_label(db: Session, execution: AIExecution) -> str | None:
    version = db.get(AIAgentVersion, execution.agent_version_id)
    return version.label if version is not None else None


def _audit(
    db: Session,
    ctx: SessionContext,
    execution: AIExecution,
    action: str,
    rating: str | None,
    reason: str | None,
) -> None:
    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action=action,
        entity_type="ai_execution",
        entity_id=execution.id,
        metadata={
            "agent": execution.agent_key,
            "capability": execution.capability,
            "rating": rating,
            "reason": reason,
        },
    )
