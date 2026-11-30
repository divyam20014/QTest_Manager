"""ADR-162: the tenant test case repository hierarchy (Domain > Product > Sub-product,
Module > Submodule). Tenant-level (no project), RLS-protected. Repository test cases
are `test_cases` rows with scope='repository' that point at a product/module here."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class _RepoNode(TenantScopedMixin):
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RepoDomain(_RepoNode, Base):
    __tablename__ = "repo_domains"
    __table_args__ = (
        CheckConstraint("char_length(btrim(name)) >= 1", name="ck_repo_domains_name"),
    )


class RepoProduct(_RepoNode, Base):
    """A product, or a sub-product when `parent_id` is set."""

    __tablename__ = "repo_products"
    __table_args__ = (
        CheckConstraint("char_length(btrim(name)) >= 1", name="ck_repo_products_name"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_repo_products_not_self"),
    )

    domain_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_domains.id"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_products.id"), nullable=True
    )


class RepoModule(_RepoNode, Base):
    """A module of a product, or a submodule when `parent_id` is set."""

    __tablename__ = "repo_modules"
    __table_args__ = (
        CheckConstraint("char_length(btrim(name)) >= 1", name="ck_repo_modules_name"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_repo_modules_not_self"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_products.id"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_modules.id"), nullable=True
    )
