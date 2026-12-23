from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, get_current_context
from app.core.db import get_db
from app.core.rate_limit import limiter, scaled
from app.core.responses import envelope
from app.schemas.user_pins import PinKind, PinListRequest
from app.services import user_pin_service

# Wave 2.5 (N12): the signed-in user's own favourites and recents. Any signed-in user
# manages their own two lists; there is no sharing and no permission code.
router = APIRouter(prefix="/me/pins", tags=["me"])


@router.get("")
@limiter.limit(scaled(120))
def get_pins(
    request: Request,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        user_pin_service.get_lists(db, ctx.tenant_id, ctx.user_id).model_dump(mode="json")
    )


@router.put("/{kind}")
@limiter.limit(scaled(120))
def replace_pins(
    request: Request,
    kind: PinKind,
    req: PinListRequest,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    items = user_pin_service.replace_list(db, ctx.tenant_id, ctx.user_id, kind, req)
    return envelope({"items": [i.model_dump(mode="json") for i in items]})
