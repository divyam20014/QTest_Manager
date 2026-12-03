from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, get_current_context
from app.core.db import get_db
from app.core.responses import envelope
from app.services import onboarding_service

router = APIRouter(tags=["onboarding"])

# Read-only and scoped to the caller's own activity, so any signed-in user may call it.


@router.get("/onboarding/checklist")
def get_checklist(
    ctx: SessionContext = Depends(get_current_context), db: Session = Depends(get_db)
) -> dict:
    out = onboarding_service.get_checklist(db, ctx.tenant_id, ctx.user_id, ctx.org_role_code)
    return envelope(out.model_dump(mode="json"))
