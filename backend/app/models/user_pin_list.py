import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class UserPinList(Base, TenantScopedMixin):
    """Wave 2.5 (N12): one user's favourites or recents, kept on the server so they follow
    the person between browsers. Private to the owner; the list is replaced as a whole."""

    __tablename__ = "user_pin_lists"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", name="uq_user_pin_lists_user_kind"),
        CheckConstraint("kind in ('favourites','recents')", name="ck_user_pin_lists_kind"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    items: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
