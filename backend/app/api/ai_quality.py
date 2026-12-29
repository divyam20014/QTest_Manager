"""Feedback on AI results and AI analytics (ADR-234).

Anyone who can open a finished AI run may rate it (`ai.agent.run`). Analytics shows counts,
rates and durations for the whole organization, with the latest evaluation baseline per
capability, to holders of `ai.agent.manage`.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, require_permission
from app.core.db import get_db
from app.core.responses import envelope
from app.schemas.ai_platform import FeedbackIn
from app.services.ai import analytics, feedback

router = APIRouter(tags=["ai-quality"])


@router.put("/ai/executions/{execution_id}/feedback")
def set_execution_feedback(
    execution_id: UUID,
    body: FeedbackIn,
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(feedback.set_feedback(db, ctx, execution_id, body).model_dump(mode="json"))


@router.delete("/ai/executions/{execution_id}/feedback", status_code=204)
def delete_execution_feedback(
    execution_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.agent.run")),
    db: Session = Depends(get_db),
) -> Response:
    feedback.delete_feedback(db, ctx, execution_id)
    return Response(status_code=204)


@router.get("/ai/analytics")
def get_ai_analytics(
    days: int = Query(30, description="7, 30 or 90"),
    ctx: SessionContext = Depends(require_permission("ai.agent.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(analytics.get_analytics(db, ctx, days).model_dump(mode="json"))
