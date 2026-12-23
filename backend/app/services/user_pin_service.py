"""Wave 2.5 (N12): a user's favourites and recents, stored per user on the server."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.errors import ValidationAppError
from app.models.user_pin_list import UserPinList
from app.schemas.user_pins import MAX_ITEMS, PinItem, PinListRequest, PinListsOut


def get_lists(db: Session, tenant_id: UUID, user_id: UUID) -> PinListsOut:
    set_tenant_context(db, str(tenant_id))
    rows = db.execute(
        select(UserPinList).where(
            UserPinList.tenant_id == tenant_id, UserPinList.user_id == user_id
        )
    ).scalars()
    by_kind = {r.kind: [PinItem.model_validate(i) for i in r.items] for r in rows}
    return PinListsOut(favourites=by_kind.get("favourites", []), recents=by_kind.get("recents", []))


def replace_list(
    db: Session, tenant_id: UUID, user_id: UUID, kind: str, req: PinListRequest
) -> list[PinItem]:
    if len(req.items) > MAX_ITEMS[kind]:
        raise ValidationAppError(f"You can keep at most {MAX_ITEMS[kind]} {kind}")
    keys = [(i.type, i.id) for i in req.items]
    if len(set(keys)) != len(keys):
        raise ValidationAppError("The same record appears twice in the list")
    set_tenant_context(db, str(tenant_id))
    row = db.execute(
        select(UserPinList).where(
            UserPinList.tenant_id == tenant_id,
            UserPinList.user_id == user_id,
            UserPinList.kind == kind,
        )
    ).scalar_one_or_none()
    payload = [i.model_dump(mode="json") for i in req.items]
    if row is None:
        db.add(UserPinList(tenant_id=tenant_id, user_id=user_id, kind=kind, items=payload))
    else:
        row.items = payload
    db.commit()
    return req.items
