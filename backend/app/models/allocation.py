"""ADR-168: allocation of repository test cases and suites to a project and its testers.

An allocation is the hand-over of repository test cases to a project. It owns one test run in
that project; execution (run cases, steps, results, defects) stays in the existing run tables.
Master data and execution are kept apart: the repository case is never executed, the project
gets its own copy (pinned to the repository version allocated), and a run case pins that copy's
version as always."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class TestAllocationGroup(Base, TenantScopedMixin):
    """The same set of test cases given in full to several testers. Each tester has their own
    allocation (and test run) in the group, so results never mix."""

    __tablename__ = "test_allocation_groups"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TestAllocation(Base, TenantScopedMixin):
    __tablename__ = "test_allocations"
    __table_args__ = (
        CheckConstraint(
            "status in ('active','completed','cancelled')", name="ck_test_allocations_status"
        ),
        CheckConstraint(
            "priority in ('Low','Medium','High','Critical')", name="ck_test_allocations_priority"
        ),
        CheckConstraint(
            "claim_cap IS NULL OR claim_cap >= 1", name="ck_test_allocations_claim_cap"
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="active", server_default="active"
    )
    priority: Mapped[str] = mapped_column(
        String, nullable=False, default="Medium", server_default="Medium"
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(String, nullable=True)
    test_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_runs.id"), nullable=False, unique=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # Testers may claim the unassigned test cases, at most `claim_cap` open ones each.
    allow_claim: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    claim_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_allocation_groups.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class TestAllocationItem(Base, TenantScopedMixin):
    __tablename__ = "test_allocation_items"
    __table_args__ = (
        UniqueConstraint("allocation_id", "repo_case_id", name="uq_allocation_items_case"),
    )

    allocation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_allocations.id"), nullable=False
    )
    repo_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id"), nullable=False
    )
    repo_case_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case_versions.id"), nullable=False
    )
    repo_case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    suite_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repo_suites.id"), nullable=True
    )
    suite_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    project_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id"), nullable=False
    )
    run_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_run_cases.id"), nullable=False, unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AllocationTemplate(Base, TenantScopedMixin):
    """A saved allocation setup: what to allocate and how to give it out, to run again with a
    new name and dates. `body` is the allocation request without its name and dates."""

    __tablename__ = "allocation_templates"

    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    body: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TestAllocationReminder(Base, TenantScopedMixin):
    """A tester was reminded about an allocated run case (`due_soon` or `overdue`); the sweep
    never reminds twice for the same case and kind."""

    __tablename__ = "test_allocation_reminders"
    __table_args__ = (
        UniqueConstraint("run_case_id", "kind", name="uq_allocation_reminders_case_kind"),
        CheckConstraint("kind in ('due_soon','overdue')", name="ck_allocation_reminders_kind"),
    )

    run_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_run_cases.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TestAllocationAssignment(Base, TenantScopedMixin):
    """Who was given an item. The run case holds the current tester; these rows are the
    history, so a reassignment never loses who had it before."""

    __tablename__ = "test_allocation_assignments"

    allocation_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_allocation_items.id"), nullable=False
    )
    assignee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    assigned_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # reassigned | cancelled | unassigned | declined
    end_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
