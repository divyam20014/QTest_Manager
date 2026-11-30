"""ADR-165: the repository approval workflow and the approvals of repository test cases.

An approval is tied to the exact version that was submitted (`test_case_version_id`) and
keeps a snapshot of the steps in force when it was submitted, so changing the workflow
later never alters a request already under review. Decisions are append-only."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TenantScopedMixin


class ApprovalWorkflow(Base, TenantScopedMixin):
    """One row per tenant. No row means the default: a single approval by anyone holding
    `repository.approve`."""

    __tablename__ = "approval_workflows"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_approval_workflows_tenant"),)

    # none: no review, publishing is one action; single: one approval; multi: ordered steps.
    mode: Mapped[str] = mapped_column(
        String, nullable=False, default="single", server_default="single"
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalWorkflowStep(Base, TenantScopedMixin):
    __tablename__ = "approval_workflow_steps"
    __table_args__ = (
        UniqueConstraint("tenant_id", "step_order", name="uq_approval_steps_order"),
        CheckConstraint("step_order >= 1", name="ck_approval_steps_order"),
    )

    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    # The role whose members decide this step (an organization Admin may always decide).
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id"), nullable=False
    )


class TestCaseApproval(Base, TenantScopedMixin):
    __tablename__ = "test_case_approvals"

    test_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id"), nullable=False
    )
    test_case_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case_versions.id"), nullable=False
    )
    submitted_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # pending | approved | rejected | withdrawn
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="pending", server_default="pending"
    )
    current_step: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # [{order, name, role_id}] in force at submission; empty = anyone with repository.approve.
    steps: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TestCaseApprovalDecision(Base, TenantScopedMixin):
    __tablename__ = "test_case_approval_decisions"
    __table_args__ = (
        UniqueConstraint("approval_id", "step_order", name="uq_approval_decisions_step"),
    )

    approval_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case_approvals.id"), nullable=False
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_name: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    decided_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
