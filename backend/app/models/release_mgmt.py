"""Phase 6: what a release needs before it ships, and the record of it being signed."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class ReleaseChecklistItem(Base, TenantScopedMixin):
    """ADR-157: a free-text thing to check off before a release, with who did and when."""

    __tablename__ = "release_checklist_items"
    __table_args__ = (
        ForeignKeyConstraint(["release_id", "project_id"], ["releases.id", "releases.project_id"]),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    release_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReleaseApproval(Base, TenantScopedMixin):
    """ADR-157: one sign-off. Append-only: the database refuses to change or delete a row, and
    the application role has no UPDATE or DELETE on the table."""

    __tablename__ = "release_approvals"
    __table_args__ = (
        ForeignKeyConstraint(["release_id", "project_id"], ["releases.id", "releases.project_id"]),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    release_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    signed_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Why it was signed with the checklist unfinished or critical defects open.
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # The readiness figures, the scope and the checklist as they were at that moment.
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
