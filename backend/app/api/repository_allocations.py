"""ADR-168: allocation of repository test cases and suites to projects and testers.

`allocation.*` permissions guard every route; the project, its membership and the testers are
checked in the service. Routes naming an allocation are project routes (the allocation's
project role applies, ADR-143).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, require_permission
from app.core.db import get_db
from app.core.responses import envelope
from app.schemas.allocation import (
    AllocationCreate,
    AllocationUpdate,
    AssignRequest,
    ReassignRequest,
)
from app.services import allocation_service as svc

router = APIRouter(prefix="/repository", tags=["repository-allocations"])


def _actor(ctx: SessionContext) -> svc.Actor:
    return svc.Actor(ctx.tenant_id, ctx.user_id, ctx.role_code, frozenset(ctx.permissions))


@router.get("/allocations")
def list_allocations(
    project_id: UUID | None = None,
    status: str | None = Query(default=None, pattern="^(active|cancelled)$"),
    assignee_id: UUID | None = None,
    search: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=100),
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    result = svc.list_allocations(
        db,
        _actor(ctx),
        project_id=project_id,
        status=status,
        assignee_id=assignee_id,
        search=search,
        page=page,
        page_size=page_size,
    )
    return envelope(result.model_dump(mode="json"))


@router.post("/allocations")
def create_allocation(
    req: AllocationCreate,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.allocate(db, _actor(ctx), req).model_dump(mode="json"))


@router.post("/allocations/preview")
def preview_allocation(
    req: AllocationCreate,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    """What the allocation would do, without saving anything."""
    return envelope(svc.preview(db, _actor(ctx), req).model_dump(mode="json"))


@router.get("/allocations/testers")
def eligible_testers(
    project_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    rows = svc.eligible_testers(db, _actor(ctx), project_id)
    return envelope([r.model_dump(mode="json") for r in rows])


@router.get("/workload")
def workload(
    project_id: UUID | None = None,
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.workload(db, _actor(ctx), project_id).model_dump(mode="json"))


@router.get("/allocations/{repo_allocation_id}")
def get_allocation(
    repo_allocation_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.get_allocation(db, _actor(ctx), repo_allocation_id).model_dump(mode="json"))


@router.patch("/allocations/{repo_allocation_id}")
def update_allocation(
    repo_allocation_id: UUID,
    req: AllocationUpdate,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.update_allocation(db, _actor(ctx), repo_allocation_id, req)
    return envelope(out.model_dump(mode="json"))


@router.post("/allocations/{repo_allocation_id}/cancel")
def cancel_allocation(
    repo_allocation_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        svc.cancel_allocation(db, _actor(ctx), repo_allocation_id).model_dump(mode="json")
    )


@router.post("/allocations/{repo_allocation_id}/assign")
def assign(
    repo_allocation_id: UUID,
    req: AssignRequest,
    ctx: SessionContext = Depends(require_permission("allocation.assign")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.assign(db, _actor(ctx), repo_allocation_id, req).model_dump(mode="json"))


@router.post("/allocations/{repo_allocation_id}/reassign")
def reassign(
    repo_allocation_id: UUID,
    req: ReassignRequest,
    ctx: SessionContext = Depends(require_permission("allocation.reassign")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.reassign(db, _actor(ctx), repo_allocation_id, req).model_dump(mode="json"))


@router.get("/allocations/{repo_allocation_id}/history")
def history(
    repo_allocation_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    rows = svc.history(db, _actor(ctx), repo_allocation_id)
    return envelope([r.model_dump(mode="json") for r in rows])
