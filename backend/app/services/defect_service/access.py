"""Defect lookups, project access and the close / verify / assign rights."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError
from app.models.defect import Defect
from app.models.project import Project
from app.services.project_service import is_assigned

# --- lookups and access -----------------------------------------------------------------


def _get_project_or_404(db: Session, tenant_id: UUID, project_id: UUID) -> Project:
    project = db.execute(
        select(Project).where(Project.tenant_id == tenant_id, Project.id == project_id)
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found")
    return project


def _require_project_access(db: Session, project: Project, role_code: str, user_id: UUID) -> None:
    if role_code in ("admin", "manager"):
        return
    if is_assigned(db, project, user_id):
        return
    raise ForbiddenError("You are not assigned to this project")


def _assigned_project_ids(db: Session, user_id: UUID) -> set[UUID]:
    from app.models.project import ProjectMember

    return set(
        db.execute(
            select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
        ).scalars()
    )


def _get_defect_or_404(
    db: Session, tenant_id: UUID, defect_id: UUID, *, for_update: bool = False
) -> Defect:
    query = select(Defect).where(Defect.tenant_id == tenant_id, Defect.id == defect_id)
    if for_update:
        # ADR-136: held until commit; populate_existing re-reads an already loaded row.
        query = query.with_for_update().execution_options(populate_existing=True)
    defect = db.execute(query).scalar_one_or_none()
    if defect is None:
        raise NotFoundError("Defect not found")
    return defect


def get_defect(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    defect_id: UUID,
    *,
    for_update: bool = False,
) -> Defect:
    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=for_update)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, user_id)
    return defect


def _has_permission(
    role_code: str,
    permissions: Collection[str] | None,
    *codes: str,
    tiers: tuple[str, ...] = (),
) -> bool:
    """True when the caller holds any of `codes`, or (legacy fallback) their access
    tier is one of `tiers`. `permissions=None` (an internal caller) uses the tier only."""
    if permissions is not None and any(c in permissions for c in codes):
        return True
    return role_code in tiers


def can_close(role_code: str, permissions: Collection[str] | None) -> bool:
    """`defect.close`, with the legacy Admin / Manager tier fallback (ADR-118)."""
    return _has_permission(role_code, permissions, "defect.close", tiers=("admin", "manager"))


def can_verify(permissions: Collection[str] | None) -> bool:
    """`permissions=None` is an internal caller, which has already decided."""
    return permissions is None or "testcase.execute" in permissions


def can_assign(role_code: str, permissions: Collection[str] | None) -> bool:
    """`defect.assign`; the seeded `defect.close` (its parent code) also satisfies it."""
    return _has_permission(role_code, permissions, "defect.assign", "defect.close")
