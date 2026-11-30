"""ADR-167: reusable repository test suites. A suite is a named, ordered collection of
repository test cases; every change to its membership or order is a new immutable version, so
what a suite held at any time is kept. Allocating a suite uses its current version."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class RepoSuite(Base, TenantScopedMixin):
    __tablename__ = "repo_suites"
    __table_args__ = (
        CheckConstraint("char_length(btrim(name)) >= 3", name="ck_repo_suites_name"),
        CheckConstraint("current_version >= 1", name="ck_repo_suites_version"),
    )

    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    # A free label that groups suites ("Regression packs", "Release 4"); the suite list can
    # be filtered by it.
    collection: Mapped[str | None] = mapped_column(String, nullable=True)
    current_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RepoSuiteVersion(Base, TenantScopedMixin):
    """Immutable: the application role has no UPDATE or DELETE on it."""

    __tablename__ = "repo_suite_versions"
    __table_args__ = (
        UniqueConstraint("suite_id", "version_number", name="uq_repo_suite_versions_number"),
    )

    suite_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_suites.id"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String, nullable=True)
    case_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RepoSuiteVersionCase(Base, TenantScopedMixin):
    __tablename__ = "repo_suite_version_cases"
    __table_args__ = (
        UniqueConstraint("suite_version_id", "test_case_id", name="uq_repo_suite_version_case"),
        UniqueConstraint("suite_version_id", "position", name="uq_repo_suite_version_position"),
    )

    suite_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_suite_versions.id"), nullable=False
    )
    test_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
