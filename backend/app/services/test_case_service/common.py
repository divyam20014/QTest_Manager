"""Shared constants and the project, case and access lookups."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import (
    ForbiddenError,
    NotFoundError,
)
from app.core.field_standards import (
    EXECUTION_STATUS_BY_RUN_CASE_STATUS,
)
from app.models.identity import User
from app.models.project import Project
from app.models.test_case import TestCase, TestCaseVersion, TestCaseVersionStep
from app.schemas.test_case import (
    StepOut,
)
from app.services import (
    notification_service,
    tester_visibility,
)
from app.services.project_service import is_assigned

SORTABLE_FIELDS = {
    "title": TestCase.title,
    "created_at": TestCase.created_at,
    "priority": TestCase.priority,
    "status": TestCase.status,
    # ADR-116: sort by the numeric part of the id, not the text.
    "display_id": TestCase.display_seq,
    "test_type": TestCase.test_type,
    "severity": TestCase.severity,
    "automation_status": TestCase.automation_status,
}


# Sorts that need the latest-execution join.
EXECUTION_SORTS = ("last_executed_at", "execution_status")


NULLABLE_SORTS = ("display_id", "test_type", "severity", "automation_status", "last_executed_at")


DEFAULT_PAGE_SIZE = 20


MAX_PAGE_SIZE = 100


EXECUTED_RUN_CASE_STATUSES = tuple(EXECUTION_STATUS_BY_RUN_CASE_STATUS)


MAX_LINKED_DEFECTS_PER_CASE = 50


EXECUTION_HISTORY_MAX_PAGE_SIZE = 100


def _get_project_or_404(db: Session, tenant_id: UUID, project_id: UUID) -> Project:
    project = db.execute(
        select(Project).where(Project.tenant_id == tenant_id, Project.id == project_id)
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found")
    return project


def _require_project_access(db: Session, project: Project, role_code: str, user_id: UUID) -> None:
    """ADR-019: tenant-wide for Admin/Manager; Tester must be assigned."""
    if role_code in ("admin", "manager"):
        return
    if is_assigned(db, project, user_id):
        return
    raise ForbiddenError("You are not assigned to this project")


def _steps_for_version(db: Session, version_id: UUID) -> list[StepOut]:
    rows = db.execute(
        select(TestCaseVersionStep)
        .where(TestCaseVersionStep.test_case_version_id == version_id)
        .order_by(TestCaseVersionStep.step_number)
    ).scalars()
    return [
        StepOut(
            step_number=r.step_number,
            action=r.action,
            expected=r.expected,
            test_data=r.test_data,
        )
        for r in rows
    ]


def _get_test_case_or_404(
    db: Session,
    tenant_id: UUID,
    test_case_id: UUID,
    *,
    include_deleted: bool = False,
    role_code: str | None = None,
    for_update: bool = False,
) -> TestCase:
    """`include_deleted` (ADR-116) is for the read-only history paths: a soft-deleted
    case stays readable by id for Admin and Manager, never for anyone else."""
    stmt = select(TestCase).where(TestCase.tenant_id == tenant_id, TestCase.id == test_case_id)
    if include_deleted:
        stmt = stmt.execution_options(include_deleted=True)
    if for_update:
        # ADR-136: held until commit. populate_existing re-reads a row the request has
        # already loaded, so the check sees what the last writer committed.
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    case = db.execute(stmt).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Test case not found")
    if case.deleted_at is not None and role_code not in ("admin", "manager"):
        raise NotFoundError("Test case not found")
    return case


def _get_current_version(db: Session, case: TestCase) -> TestCaseVersion:
    version = db.execute(
        select(TestCaseVersion).where(TestCaseVersion.id == case.current_version_id)
    ).scalar_one()
    return version


def _authorize_case_access(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, case: TestCase
) -> None:
    project = _get_project_or_404(db, tenant_id, case.own_project_id)
    _require_project_access(db, project, role_code, user_id)
    # ADR-093: a scoped Tester gets 404 (no existence leak) for unassigned cases.
    tester_visibility.assert_case_visible(db, tenant_id, role_code, user_id, case.id)


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _notify_assignee(
    db: Session, tenant_id: UUID, actor_user_id: UUID, assignee_id: UUID, case: TestCase
) -> None:
    assignee = db.execute(select(User).where(User.id == assignee_id)).scalar_one_or_none()
    if assignee is None:
        return
    notification_service.notify(
        db,
        tenant_id,
        actor_user_id,
        assignee_id,
        assignee.email,
        "test_case_assigned",
        "A test case was assigned to you",
        f'"{case.title}" was assigned to you.',
        "test_case",
        case.id,
    )
