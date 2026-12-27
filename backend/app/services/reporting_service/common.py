"""Shared by every report: project access, project lookup, percentages and the date helpers."""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError
from app.models.identity import User
from app.models.project import Project, ProjectMember

COMPLETED_RUN_CASE_STATUSES = ("passed", "failed", "blocked", "ignored")


# `defect_service.compute_aging` falls back to this budget for an unknown severity.
DEFAULT_SLA_DAYS = 10


def accessible_project_ids(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID
) -> set[UUID] | None:
    """ADR-027: Tester's dashboard/reporting scope mirrors ADR-019's
    assigned-projects restriction; None means tenant-wide (Admin/Manager)."""
    if role_code != "tester":
        return None
    owned = set(
        db.execute(
            select(Project.id).where(Project.tenant_id == tenant_id, Project.owner_id == user_id)
        ).scalars()
    )
    member_of = set(
        db.execute(
            select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
        ).scalars()
    )
    return owned | member_of


def _resolve_user_names(db: Session, user_ids: set[UUID]) -> dict[UUID, str]:
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).tuples().all()
    return dict(rows)


def _get_project_or_404(db: Session, tenant_id: UUID, project_id: UUID) -> Project:
    project = db.execute(
        select(Project).where(Project.tenant_id == tenant_id, Project.id == project_id)
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found")
    return project


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _pct(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator * 100, 1) if denominator else None


def _require_project_scope(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID
) -> Project:
    """403 for a project outside a Tester's scope, 404 for an unknown project (like the other
    project-scoped reports); the caller can never aggregate another project."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if accessible is not None and project_id not in accessible:
        raise ForbiddenError("Project not accessible")
    return _get_project_or_404(db, tenant_id, project_id)


def _percentage(numerator: int, denominator: int) -> float | None:
    return round(100 * numerator / denominator, 1) if denominator else None


def _today() -> date:
    return datetime.now(UTC).date()
