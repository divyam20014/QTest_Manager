"""AI usage reporting.

ADR-229 moved the AI features themselves to the agent platform
(app/services/ai/): capabilities.py holds what used to be here, run in the
background through executions.py. What stays is the per-tenant usage summary.
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.models.ai_usage import AIUsageLog
from app.schemas.ai import AIUsageSummaryOut


def get_usage_summary(db: Session, tenant_id: UUID) -> AIUsageSummaryOut:
    set_tenant_context(db, str(tenant_id))
    row = db.execute(
        select(
            func.count(AIUsageLog.id),
            func.count(AIUsageLog.id).filter(AIUsageLog.success.is_(True)),
            func.coalesce(func.sum(AIUsageLog.prompt_tokens), 0),
            func.coalesce(func.sum(AIUsageLog.completion_tokens), 0),
            func.coalesce(func.sum(AIUsageLog.total_tokens), 0),
        ).where(AIUsageLog.tenant_id == tenant_id)
    ).one()
    return AIUsageSummaryOut(
        total_requests=row[0],
        successful_requests=row[1],
        total_prompt_tokens=row[2],
        total_completion_tokens=row[3],
        total_tokens=row[4],
    )
