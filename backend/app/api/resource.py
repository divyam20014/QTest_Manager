"""Phase 6 (ADR-158): allocations, work logs and workload."""

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import (
    SessionContext,
    get_current_context,
    require_permission,
    require_project_permission,
)
from app.core.db import get_db
from app.core.responses import envelope
from app.schemas.resource import (
    AllocationCreateRequest,
    AllocationUpdateRequest,
    WorkLogCreateRequest,
    WorkLogUpdateRequest,
)
from app.services import resource_service

router = APIRouter(tags=["resources"])


@router.get("/projects/{project_id}/allocations")
def list_allocations(
    project_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    rows = resource_service.list_allocations(
        db, ctx.tenant_id, ctx.role_code, ctx.user_id, project_id
    )
    return envelope([r.model_dump(mode="json") for r in rows])


@router.post("/projects/{project_id}/allocations")
def create_allocation(
    project_id: UUID,
    req: AllocationCreateRequest,
    ctx: SessionContext = Depends(require_project_permission("project.members.manage")),
    db: Session = Depends(get_db),
) -> dict:
    out = resource_service.create_allocation(
        db,
        ctx.tenant_id,
        ctx.role_code,
        ctx.user_id,
        project_id,
        person_id=req.user_id,
        hours=req.hours_per_week,
        start=req.start_date,
        end=req.end_date,
    )
    return envelope(out.model_dump(mode="json"))


@router.patch("/allocations/{allocation_id}")
def update_allocation(
    allocation_id: UUID,
    req: AllocationUpdateRequest,
    ctx: SessionContext = Depends(require_permission("project.members.manage")),
    db: Session = Depends(get_db),
) -> dict:
    out = resource_service.update_allocation(
        db, ctx.tenant_id, ctx.role_code, ctx.user_id, allocation_id, req.model_dump()
    )
    return envelope(out.model_dump(mode="json"))


@router.delete("/allocations/{allocation_id}")
def delete_allocation(
    allocation_id: UUID,
    ctx: SessionContext = Depends(require_permission("project.members.manage")),
    db: Session = Depends(get_db),
) -> dict:
    resource_service.delete_allocation(db, ctx.tenant_id, ctx.role_code, ctx.user_id, allocation_id)
    return envelope({"deleted": True})


@router.post("/tasks/{task_id}/work-logs")
def add_work_log(
    task_id: UUID,
    req: WorkLogCreateRequest,
    ctx: SessionContext = Depends(require_permission("worklog.record")),
    db: Session = Depends(get_db),
) -> dict:
    out = resource_service.add_work_log(
        db,
        ctx.tenant_id,
        ctx.role_code,
        ctx.user_id,
        task_id,
        day=req.work_date,
        hours=req.hours,
        note=req.note,
    )
    return envelope(out.model_dump(mode="json"))


@router.get("/tasks/{task_id}/time")
def task_time(
    task_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    out = resource_service.task_time(db, ctx.tenant_id, ctx.role_code, ctx.user_id, task_id)
    return envelope(out.model_dump(mode="json"))


@router.patch("/work-logs/{log_id}")
def update_work_log(
    log_id: UUID,
    req: WorkLogUpdateRequest,
    ctx: SessionContext = Depends(require_permission("worklog.record")),
    db: Session = Depends(get_db),
) -> dict:
    changes = {k: getattr(req, k) for k in req.model_fields_set}
    out = resource_service.update_work_log(
        db, ctx.tenant_id, ctx.role_code, ctx.user_id, log_id, changes
    )
    return envelope(out.model_dump(mode="json"))


@router.delete("/work-logs/{log_id}")
def delete_work_log(
    log_id: UUID,
    ctx: SessionContext = Depends(require_permission("worklog.record")),
    db: Session = Depends(get_db),
) -> dict:
    resource_service.delete_work_log(db, ctx.tenant_id, ctx.role_code, ctx.user_id, log_id)
    return envelope({"deleted": True})


@router.get("/projects/{project_id}/work-logs")
def list_work_logs(
    project_id: UUID,
    user_id: UUID | None = None,
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    items, total = resource_service.list_work_logs(
        db,
        ctx.tenant_id,
        ctx.role_code,
        ctx.user_id,
        project_id,
        person_id=user_id,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
    )
    return envelope({"items": [i.model_dump(mode="json") for i in items], "total": total})


@router.get("/projects/{project_id}/workload")
def workload(
    project_id: UUID,
    start: date | None = None,
    weeks: int = Query(default=8, ge=1, le=26),
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    out = resource_service.workload(
        db,
        ctx.tenant_id,
        ctx.role_code,
        ctx.user_id,
        project_id,
        start=start or datetime.now(UTC).date(),
        weeks=weeks,
    )
    return envelope(out.model_dump(mode="json"))
