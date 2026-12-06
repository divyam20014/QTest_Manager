"""ADR-164: the tenant test case repository. Every route is guarded by a `repository.*`
permission; there is no project, so no project role applies here."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.repository_scope import require_full_repository
from app.core.auth import SessionContext, require_permission
from app.core.db import get_db
from app.core.responses import envelope
from app.schemas.repository import (
    CopyFromGlobalRequest,
    DomainCreate,
    DomainUpdate,
    ModuleCreate,
    ModuleUpdate,
    ProductCreate,
    ProductUpdate,
    RepoBulkRequest,
    RepoBulkReviewRequest,
    RepoCaseCreate,
    RepoCaseUpdate,
)
from app.schemas.repository_approval import DecisionRequest, RejectRequest, WorkflowIn
from app.services import repository_approval_service as approvals
from app.services import repository_service as svc

router = APIRouter(prefix="/repository", tags=["repository"])


def _assignee(ctx: SessionContext) -> UUID | None:
    """The user to narrow the repository to: a tester sees only what was allocated to them."""
    if svc.is_assignee_scoped(ctx.org_role_code, ctx.org_permissions):
        return ctx.user_id
    return None


def _visible(db: Session, ctx: SessionContext, case_id: UUID) -> None:
    who = _assignee(ctx)
    if who is not None:
        svc.assert_case_assigned(db, ctx.tenant_id, who, case_id)


# --- hierarchy ---------------------------------------------------------------------------


@router.get("/hierarchy")
def get_hierarchy(
    ctx: SessionContext = Depends(require_permission("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.get_hierarchy(db, ctx.tenant_id, _assignee(ctx)).model_dump(mode="json"))


@router.post("/domains")
def create_domain(
    req: DomainCreate,
    ctx: SessionContext = Depends(require_permission("repository.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.create_domain(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json"))


@router.patch("/domains/{repo_domain_id}")
def update_domain(
    repo_domain_id: UUID,
    req: DomainUpdate,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.update_domain(db, ctx.tenant_id, ctx.user_id, repo_domain_id, req)
    return envelope(out.model_dump(mode="json"))


@router.delete("/domains/{repo_domain_id}")
def delete_domain(
    repo_domain_id: UUID,
    cascade: bool = False,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    svc.delete_domain(db, ctx.tenant_id, ctx.user_id, repo_domain_id, cascade=cascade)
    return envelope({"deleted": True})


@router.post("/products")
def create_product(
    req: ProductCreate,
    ctx: SessionContext = Depends(require_permission("repository.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.create_product(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json"))


@router.patch("/products/{repo_product_id}")
def update_product(
    repo_product_id: UUID,
    req: ProductUpdate,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.update_product(db, ctx.tenant_id, ctx.user_id, repo_product_id, req)
    return envelope(out.model_dump(mode="json"))


@router.delete("/products/{repo_product_id}")
def delete_product(
    repo_product_id: UUID,
    cascade: bool = False,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    svc.delete_product(db, ctx.tenant_id, ctx.user_id, repo_product_id, cascade=cascade)
    return envelope({"deleted": True})


@router.post("/modules")
def create_module(
    req: ModuleCreate,
    ctx: SessionContext = Depends(require_permission("repository.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.create_module(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json"))


@router.patch("/modules/{repo_module_id}")
def update_module(
    repo_module_id: UUID,
    req: ModuleUpdate,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.update_module(db, ctx.tenant_id, ctx.user_id, repo_module_id, req)
    return envelope(out.model_dump(mode="json"))


@router.delete("/modules/{repo_module_id}")
def delete_module(
    repo_module_id: UUID,
    cascade: bool = False,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    svc.delete_module(db, ctx.tenant_id, ctx.user_id, repo_module_id, cascade=cascade)
    return envelope({"deleted": True})


# --- cases -------------------------------------------------------------------------------


@router.get("/test-cases")
def list_cases(
    search: str | None = Query(default=None, max_length=200),
    domain_id: UUID | None = None,
    product_id: UUID | None = None,
    module_id: UUID | None = None,
    unclassified: bool = False,
    archived: bool = False,
    status: str | None = Query(
        default=None, pattern="^(draft|ready_for_review|approved|deprecated)$"
    ),
    priority: str | None = Query(default=None, max_length=64),
    test_type: str | None = Query(default=None, max_length=64),
    automation_status: str | None = Query(default=None, max_length=64),
    source: str | None = Query(default=None, pattern="^(global|own)$"),
    sort: str = Query(default="created", pattern="^(created|id|title|priority)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    ctx: SessionContext = Depends(require_permission("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    result = svc.list_cases(
        db,
        ctx.tenant_id,
        search=search,
        domain_id=domain_id,
        product_id=product_id,
        module_id=module_id,
        unclassified=unclassified,
        archived=archived,
        status=status,
        priority=priority,
        test_type=test_type,
        automation_status=automation_status,
        source=source,
        assignee_id=_assignee(ctx),
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return envelope(result.model_dump(mode="json"))


@router.post("/test-cases")
def create_case(
    req: RepoCaseCreate,
    ctx: SessionContext = Depends(require_permission("repository.create")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.create_case(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json"))


# Declared before /test-cases/{repo_case_id} so "bulk" is never read as an id.
@router.post("/test-cases/bulk")
def bulk_cases(
    req: RepoBulkRequest,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.bulk(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json"))


@router.post("/test-cases/bulk-review")
def bulk_review(
    req: RepoBulkReviewRequest,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    result = approvals.bulk_review(
        db, ctx.tenant_id, ctx.user_id, ctx.role_code, ctx.permissions, req
    )
    return envelope(result.model_dump(mode="json"))


# ADR-186: deleted cases can be listed and brought back. "trash" is declared before the id route.
@router.get("/test-cases/trash")
def trash(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    ctx: SessionContext = Depends(require_full_repository("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    result = svc.list_trash(db, ctx.tenant_id, page=page, page_size=page_size)
    return envelope(result.model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/undelete")
def undelete_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_full_repository("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    svc.undelete_case(db, ctx.tenant_id, ctx.user_id, repo_case_id)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.get("/test-cases/{repo_case_id}")
def get_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


def _detail(db: Session, ctx: SessionContext, case_id: UUID):  # type: ignore[no-untyped-def]
    _visible(db, ctx, case_id)
    out = svc.get_case(db, ctx.tenant_id, case_id)
    out.current_approval = approvals.current_approval(
        db, ctx.tenant_id, case_id, ctx.user_id, ctx.role_code
    )
    return out


@router.patch("/test-cases/{repo_case_id}")
def update_case(
    repo_case_id: UUID,
    req: RepoCaseUpdate,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    svc.update_case(db, ctx.tenant_id, ctx.user_id, repo_case_id, req)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.delete("/test-cases/{repo_case_id}")
def delete_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    svc.delete_case(db, ctx.tenant_id, ctx.user_id, repo_case_id)
    return envelope({"deleted": True})


# --- review, approval, archive (ADR-165) ---------------------------------------------------


@router.post("/test-cases/{repo_case_id}/submit")
def submit_case(
    repo_case_id: UUID,
    req: DecisionRequest | None = None,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.submit(
        db,
        ctx.tenant_id,
        ctx.user_id,
        ctx.permissions,
        repo_case_id,
        req.expected_version if req else None,
    )
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/approve")
def approve_case(
    repo_case_id: UUID,
    req: DecisionRequest | None = None,
    ctx: SessionContext = Depends(require_permission("repository.approve")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.approve(
        db,
        ctx.tenant_id,
        ctx.user_id,
        ctx.role_code,
        repo_case_id,
        req.comment if req else None,
        req.expected_version if req else None,
    )
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/reject")
def reject_case(
    repo_case_id: UUID,
    req: RejectRequest,
    ctx: SessionContext = Depends(require_permission("repository.approve")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.reject(db, ctx.tenant_id, ctx.user_id, ctx.role_code, repo_case_id, req.reason, None)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/withdraw")
def withdraw_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.withdraw(db, ctx.tenant_id, ctx.user_id, ctx.role_code, repo_case_id)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/deprecate")
def deprecate_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.publish")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.deprecate(db, ctx.tenant_id, ctx.user_id, repo_case_id)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/archive")
def archive_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.archive(db, ctx.tenant_id, ctx.user_id, repo_case_id)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.post("/test-cases/{repo_case_id}/restore")
def restore_case(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.edit")),
    db: Session = Depends(get_db),
) -> dict:
    approvals.restore(db, ctx.tenant_id, ctx.user_id, repo_case_id)
    return envelope(_detail(db, ctx, repo_case_id).model_dump(mode="json"))


@router.get("/test-cases/{repo_case_id}/approvals")
def case_approvals(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    _visible(db, ctx, repo_case_id)
    rows = approvals.list_approvals(db, ctx.tenant_id, repo_case_id, ctx.user_id, ctx.role_code)
    return envelope([r.model_dump(mode="json") for r in rows])


@router.get("/test-cases/{repo_case_id}/versions")
def case_versions(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    _visible(db, ctx, repo_case_id)
    rows = approvals.list_versions(db, ctx.tenant_id, repo_case_id)
    return envelope([r.model_dump(mode="json") for r in rows])


@router.get("/test-cases/{repo_case_id}/versions/compare")
def compare_case_versions(
    repo_case_id: UUID,
    from_version: int = Query(ge=1),
    to_version: int = Query(ge=1),
    ctx: SessionContext = Depends(require_permission("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    _visible(db, ctx, repo_case_id)
    out = approvals.compare(db, ctx.tenant_id, repo_case_id, from_version, to_version)
    return envelope(out.model_dump(mode="json"))


@router.get("/test-cases/{repo_case_id}/history")
def case_history(
    repo_case_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.audit.view")),
    db: Session = Depends(get_db),
) -> dict:
    rows = approvals.history(db, ctx.tenant_id, repo_case_id)
    return envelope([r.model_dump(mode="json") for r in rows])


@router.get("/approvals")
def approvals_inbox(
    mine: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    out = approvals.inbox(
        db, ctx.tenant_id, ctx.user_id, ctx.role_code, mine=mine, page=page, page_size=page_size
    )
    return envelope(out.model_dump(mode="json"))


@router.get("/settings/approval")
def get_approval_settings(
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(approvals.get_workflow(db, ctx.tenant_id).model_dump(mode="json"))


@router.get("/settings/approval/roles")
def approval_roles(
    ctx: SessionContext = Depends(require_permission("repository.settings.manage")),
    db: Session = Depends(get_db),
) -> dict:
    rows = approvals.approver_roles(db, ctx.tenant_id)
    return envelope([r.model_dump(mode="json") for r in rows])


@router.put("/settings/approval")
def set_approval_settings(
    req: WorkflowIn,
    ctx: SessionContext = Depends(require_permission("repository.settings.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        approvals.set_workflow(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json")
    )


@router.post("/copy-from-global")
def copy_from_global(
    req: CopyFromGlobalRequest,
    ctx: SessionContext = Depends(require_permission("repository.global.copy")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        svc.copy_from_global(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json")
    )
