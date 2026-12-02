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
    DeclineRequest,
    ReassignRequest,
    TemplateCreate,
    TemplateUse,
)
from app.services import allocation_self_service as own
from app.services import allocation_service as svc

router = APIRouter(prefix="/repository", tags=["repository-allocations"])


def _actor(ctx: SessionContext) -> svc.Actor:
    return svc.Actor(ctx.tenant_id, ctx.user_id, ctx.role_code, frozenset(ctx.permissions))


@router.get("/allocations")
def list_allocations(
    project_id: UUID | None = None,
    status: str | None = Query(default=None, pattern="^(active|completed|cancelled)$"),
    assignee_id: UUID | None = None,
    group_id: UUID | None = None,
    suite_id: UUID | None = None,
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
        group_id=group_id,
        suite_id=suite_id,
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


@router.get("/allocations/groups/{repo_allocation_group_id}")
def get_group(
    repo_allocation_group_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    """One set given in full to several testers: every member allocation with its progress."""
    return envelope(
        svc.get_group(db, _actor(ctx), repo_allocation_group_id).model_dump(mode="json")
    )


@router.post("/allocations/groups/{repo_allocation_group_id}/cancel")
def cancel_group(
    repo_allocation_group_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.cancel_group(db, _actor(ctx), repo_allocation_group_id)
    return envelope(out.model_dump(mode="json"))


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


# --- ADR-176: what a tester does with allocated work -------------------------------------------
# Keyed by the run case; a tester needs `testcase.execute`, not `allocation.*`.


@router.get("/claimable")
def claimable(
    ctx: SessionContext = Depends(require_permission("testcase.execute")),
    db: Session = Depends(get_db),
) -> dict:
    """Unassigned test cases of allocations that allow claiming, in the caller's projects."""
    rows = own.claimable(db, _actor(ctx))
    return envelope([r.model_dump(mode="json") for r in rows])


@router.post("/allocation-items/{test_run_case_id}/accept")
def accept_item(
    test_run_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("testcase.execute")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(own.accept(db, _actor(ctx), test_run_case_id).model_dump(mode="json"))


@router.post("/allocation-items/{test_run_case_id}/decline")
def decline_item(
    test_run_case_id: UUID,
    req: DeclineRequest,
    ctx: SessionContext = Depends(require_permission("testcase.execute")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(own.decline(db, _actor(ctx), test_run_case_id, req).model_dump(mode="json"))


@router.post("/allocation-items/{test_run_case_id}/claim")
def claim_item(
    test_run_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("testcase.execute")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(own.claim(db, _actor(ctx), test_run_case_id).model_dump(mode="json"))


# --- ADR-176: allocation templates --------------------------------------------------------------


@router.get("/allocation-templates")
def list_templates(
    ctx: SessionContext = Depends(require_permission("allocation.view")),
    db: Session = Depends(get_db),
) -> dict:
    rows = own.list_templates(db, _actor(ctx))
    return envelope([r.model_dump(mode="json") for r in rows])


@router.post("/allocation-templates")
def create_template(
    req: TemplateCreate,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(own.create_template(db, _actor(ctx), req).model_dump(mode="json"))


@router.delete("/allocation-templates/{template_id}")
def delete_template(
    template_id: UUID,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    own.delete_template(db, _actor(ctx), template_id)
    return envelope({"deleted": True})


@router.post("/allocation-templates/{template_id}/use")
def use_template(
    template_id: UUID,
    req: TemplateUse,
    ctx: SessionContext = Depends(require_permission("allocation.create")),
    db: Session = Depends(get_db),
) -> dict:
    """Allocate a saved setup again with a new name and dates."""
    out = own.use_template(db, _actor(ctx), template_id, req)
    return envelope(out.model_dump(mode="json"))
