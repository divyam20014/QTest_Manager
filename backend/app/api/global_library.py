"""ADR-163: the global test case library.

`platform_router` (/platform/global-library): Platform Admin authoring, session-cookie auth
of the platform plane. `tenant_router` (/repository/global): read-only for tenants, needs
`repository.global.view` and a plan that includes the library.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.repository_scope import require_full_repository
from app.core.auth import SessionContext
from app.core.db import get_db
from app.core.platform_auth import require_platform_admin
from app.core.responses import envelope
from app.models.identity import PlatformAdmin
from app.schemas.global_library import GlobalCaseCreateRequest, GlobalCaseUpdateRequest
from app.services import global_library_service as svc

platform_router = APIRouter(prefix="/platform/global-library", tags=["global-library-platform"])
tenant_router = APIRouter(prefix="/repository/global", tags=["global-library"])


# --- Platform Admin ---------------------------------------------------------------------


@platform_router.get("/test-cases")
def admin_list_cases(
    search: str | None = Query(default=None, max_length=200),
    domain: str | None = Query(default=None, max_length=120),
    product: str | None = Query(default=None, max_length=120),
    module: str | None = Query(default=None, max_length=120),
    priority: str | None = Query(default=None, max_length=20),
    test_type: str | None = Query(default=None, max_length=120),
    status: str | None = Query(default=None, pattern="^(draft|published|retired)$"),
    sort: str = Query(default="updated", pattern="^(updated|id|domain)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    result = svc.list_cases_admin(
        db,
        search=search,
        domain=domain,
        product=product,
        module=module,
        priority=priority,
        test_type=test_type,
        status=status,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return envelope(result.model_dump(mode="json"))


@platform_router.post("/test-cases")
def admin_create_case(
    req: GlobalCaseCreateRequest,
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    return envelope(svc.create_case(db, admin.id, req).model_dump(mode="json"))


@platform_router.get("/test-cases/{case_id}")
def admin_get_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    return envelope(svc.get_case_admin(db, case_id).model_dump(mode="json"))


@platform_router.patch("/test-cases/{case_id}")
def admin_update_case(
    case_id: UUID,
    req: GlobalCaseUpdateRequest,
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    return envelope(svc.update_case(db, admin.id, case_id, req).model_dump(mode="json"))


@platform_router.post("/test-cases/{case_id}/publish")
def admin_publish_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    return envelope(svc.publish_case(db, admin.id, case_id).model_dump(mode="json"))


@platform_router.post("/test-cases/{case_id}/retire")
def admin_retire_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    return envelope(svc.set_retired(db, admin.id, case_id, True).model_dump(mode="json"))


@platform_router.post("/test-cases/{case_id}/restore")
def admin_restore_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    admin: PlatformAdmin = Depends(require_platform_admin),
) -> dict:
    return envelope(svc.set_retired(db, admin.id, case_id, False).model_dump(mode="json"))


# --- Tenant (read-only) -------------------------------------------------------------------


@tenant_router.get("/test-cases")
def list_global_cases(
    search: str | None = Query(default=None, max_length=200),
    domain: str | None = Query(default=None, max_length=120),
    product: str | None = Query(default=None, max_length=120),
    module: str | None = Query(default=None, max_length=120),
    priority: str | None = Query(default=None, max_length=20),
    test_type: str | None = Query(default=None, max_length=120),
    sort: str = Query(default="updated", pattern="^(updated|id|domain)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    ctx: SessionContext = Depends(require_full_repository("repository.global.view")),
    db: Session = Depends(get_db),
) -> dict:
    result = svc.list_published(
        db,
        ctx.tenant_id,
        search=search,
        domain=domain,
        product=product,
        module=module,
        priority=priority,
        test_type=test_type,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return envelope(result.model_dump(mode="json"))


@tenant_router.get("/facets")
def global_facets(
    ctx: SessionContext = Depends(require_full_repository("repository.global.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.facets(db, ctx.tenant_id).model_dump(mode="json"))


@tenant_router.get("/test-cases/{case_id}")
def get_global_case(
    case_id: UUID,
    ctx: SessionContext = Depends(require_full_repository("repository.global.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.get_published(db, ctx.tenant_id, case_id).model_dump(mode="json"))
