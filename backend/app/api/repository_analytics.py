"""ADR-170: read-only repository analytics (needs `repository.view`; allocation figures also
need `allocation.view`)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.repository_scope import require_full_repository
from app.core.auth import SessionContext
from app.core.db import get_db
from app.core.responses import envelope
from app.services import repository_analytics_service as svc
from app.services.allocation_service import Actor

router = APIRouter(prefix="/repository", tags=["repository-analytics"])


@router.get("/analytics")
def repository_analytics(
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    actor = Actor(ctx.tenant_id, ctx.user_id, ctx.role_code, frozenset(ctx.permissions))
    return envelope(svc.analytics(db, actor))
