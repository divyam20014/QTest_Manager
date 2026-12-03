"""ADR-167: reusable repository test suites (collections of repository test cases, with version
history). Reading needs `repository.view`; changing needs `repository.suite.manage`."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.repository_scope import require_full_repository
from app.core.auth import SessionContext, require_permission
from app.core.db import get_db
from app.core.responses import envelope
from app.schemas.repository_suite import (
    RestoreVersion,
    SuiteCasesSet,
    SuiteCreate,
    SuiteUpdate,
)
from app.services import repository_suite_service as svc

router = APIRouter(prefix="/repository/suites", tags=["repository-suites"])


@router.get("")
def list_suites(
    search: str | None = Query(default=None, max_length=200),
    collection: str | None = Query(default=None, max_length=80),
    archived: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    result = svc.list_suites(
        db,
        ctx.tenant_id,
        search=search,
        collection=collection,
        archived=archived,
        page=page,
        page_size=page_size,
    )
    return envelope(result.model_dump(mode="json"))


@router.get("/collections")
def list_collections(
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope([c.model_dump(mode="json") for c in svc.list_collections(db, ctx.tenant_id)])


@router.post("")
def create_suite(
    req: SuiteCreate,
    ctx: SessionContext = Depends(require_permission("repository.suite.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(svc.create_suite(db, ctx.tenant_id, ctx.user_id, req).model_dump(mode="json"))


@router.get("/{repo_suite_id}")
def get_suite(
    repo_suite_id: UUID,
    version: int | None = Query(default=None, ge=1),
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        svc.get_suite(db, ctx.tenant_id, repo_suite_id, version).model_dump(mode="json")
    )


@router.patch("/{repo_suite_id}")
def update_suite(
    repo_suite_id: UUID,
    req: SuiteUpdate,
    ctx: SessionContext = Depends(require_permission("repository.suite.manage")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.update_suite(db, ctx.tenant_id, ctx.user_id, repo_suite_id, req)
    return envelope(out.model_dump(mode="json"))


@router.put("/{repo_suite_id}/cases")
def set_cases(
    repo_suite_id: UUID,
    req: SuiteCasesSet,
    ctx: SessionContext = Depends(require_permission("repository.suite.manage")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.set_cases(db, ctx.tenant_id, ctx.user_id, repo_suite_id, req)
    return envelope(out.model_dump(mode="json"))


@router.get("/{repo_suite_id}/versions")
def list_versions(
    repo_suite_id: UUID,
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    rows = svc.list_versions(db, ctx.tenant_id, repo_suite_id)
    return envelope([r.model_dump(mode="json") for r in rows])


@router.get("/{repo_suite_id}/versions/compare")
def compare_versions(
    repo_suite_id: UUID,
    from_version: int = Query(ge=1),
    to_version: int = Query(ge=1),
    ctx: SessionContext = Depends(require_full_repository("repository.view")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.compare_versions(db, ctx.tenant_id, repo_suite_id, from_version, to_version)
    return envelope(out.model_dump(mode="json"))


@router.post("/{repo_suite_id}/versions/{version}/restore")
def restore_version(
    repo_suite_id: UUID,
    version: int,
    req: RestoreVersion | None = None,
    ctx: SessionContext = Depends(require_permission("repository.suite.manage")),
    db: Session = Depends(get_db),
) -> dict:
    out = svc.restore_version(
        db, ctx.tenant_id, ctx.user_id, repo_suite_id, version, req.note if req else None
    )
    return envelope(out.model_dump(mode="json"))


@router.post("/{repo_suite_id}/archive")
def archive_suite(
    repo_suite_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.suite.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        svc.archive_suite(db, ctx.tenant_id, ctx.user_id, repo_suite_id).model_dump(mode="json")
    )


@router.post("/{repo_suite_id}/restore")
def restore_suite(
    repo_suite_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.suite.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        svc.restore_suite(db, ctx.tenant_id, ctx.user_id, repo_suite_id).model_dump(mode="json")
    )
