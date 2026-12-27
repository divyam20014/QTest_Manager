"""Shared constants, the actor and result shapes, and project access and tester checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import _load_role_and_permissions
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.project_access import access_for_project, tier_of
from app.models.allocation import (
    TestAllocation,
    TestAllocationGroup,
    TestAllocationItem,
)
from app.models.execution import TestRun
from app.models.identity import User
from app.models.project import Project, ProjectMember
from app.schemas.allocation import (
    Problem,
    TesterLoad,
)
from app.services import (
    execution_service,
)
from app.services.project_service import is_assigned

_CHUNK = 5000  # ids per IN (...) read


OPEN = ("pending", "in_progress", "blocked")


DONE = ("passed", "failed", "ignored")


DEFAULT_PAGE_SIZE = 25


_ALL = {"include_repository": True, "include_deleted": True}


@dataclass(frozen=True)
class Actor:
    tenant_id: UUID
    user_id: UUID
    role_code: str
    permissions: frozenset[str]


@dataclass
class _Source:
    case_id: UUID
    suite_id: UUID | None = None
    suite_version: int | None = None


@dataclass
class _Created:
    allocations: list[TestAllocation]
    group: TestAllocationGroup | None
    items: list[TestAllocationItem]
    stats: _Stats
    loads: list[TesterLoad]
    unassigned: int
    case_count: int = 0
    allocation_count: int = 0


@dataclass
class _Stats:
    created: int = 0
    refreshed: int = 0
    reused: int = 0
    modules: int = 0
    excluded: list[Problem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _visible_project_ids(db: Session, actor: Actor) -> set[UUID] | None:
    """None = every project of the organization (Admin, or `project.view.all`)."""
    if actor.role_code == "admin" or "project.view.all" in actor.permissions:
        return None
    rows = db.execute(
        select(ProjectMember.project_id).where(ProjectMember.user_id == actor.user_id)
    ).scalars()
    owned = db.execute(
        select(Project.id).where(
            Project.tenant_id == actor.tenant_id, Project.owner_id == actor.user_id
        )
    ).scalars()
    return {*rows, *owned}


def _project(db: Session, actor: Actor, project_id: UUID, *, writable: bool) -> Project:
    project = db.execute(
        select(Project).where(Project.tenant_id == actor.tenant_id, Project.id == project_id)
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found")
    visible = _visible_project_ids(db, actor)
    if visible is not None and project.id not in visible:
        raise ForbiddenError("You are not assigned to this project")
    if writable and project.archived_at is not None:
        raise ConflictError("This project is archived, so it is read-only")
    return project


def _can_execute(db: Session, tenant_id: UUID, project: Project, user: User) -> bool:
    try:
        role_code, _display, perms = _load_role_and_permissions(db, tenant_id, user.id)
    except UnauthorizedError:
        return False
    _tier, project_perms = access_for_project(
        db, user.id, tier_of(role_code, perms), perms, project.id
    )
    return "testcase.execute" in project_perms


def _validate_testers(
    db: Session, tenant_id: UUID, project: Project, ids: list[UUID]
) -> dict[UUID, User]:
    """Every tester is an active user of this organization, a member (or the owner) of the
    project, and may execute tests in it."""
    if not ids:
        return {}
    users = {
        u.id: u
        for u in db.execute(
            select(User).where(User.tenant_id == tenant_id, User.id.in_(ids))
        ).scalars()
    }
    problems: list[str] = []
    for uid in ids:
        user = users.get(uid)
        if user is None:
            problems.append(f"{uid}: no such user")
        elif not user.is_active:
            problems.append(f"{user.name}: the account is not active")
        elif not is_assigned(db, project, uid):
            problems.append(f"{user.name}: not a member of this project")
        elif not _can_execute(db, tenant_id, project, user):
            problems.append(f"{user.name}: cannot execute tests in this project")
    if problems:
        raise ValidationAppError(
            "These testers cannot be given test cases: " + "; ".join(problems),
            fields={"assignee_ids": "invalid"},
        )
    return users


def _get(db: Session, actor: Actor, allocation_id: UUID, *, lock: bool = False) -> TestAllocation:
    stmt = select(TestAllocation).where(
        TestAllocation.tenant_id == actor.tenant_id, TestAllocation.id == allocation_id
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    allocation = db.execute(stmt).scalar_one_or_none()
    visible = _visible_project_ids(db, actor)
    if allocation is None or (visible is not None and allocation.project_id not in visible):
        raise NotFoundError("Allocation not found")
    return allocation


def _writable(
    db: Session, actor: Actor, allocation_id: UUID
) -> tuple[TestAllocation, Project, TestRun]:
    allocation = _get(db, actor, allocation_id, lock=True)
    project = _project(db, actor, allocation.project_id, writable=True)
    execution_service._require_project_access(db, project, actor.role_code, actor.user_id)
    if allocation.status != "active":
        raise ConflictError("This allocation was cancelled")
    run = execution_service._get_run_or_404(db, actor.tenant_id, allocation.test_run_id)
    if run.finished_at is not None:
        raise ConflictError("The test run of this allocation is finished")
    return allocation, project, run
