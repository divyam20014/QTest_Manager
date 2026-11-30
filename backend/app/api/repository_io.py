"""ADR-166: import and export of repository test cases (template, preview, commit, history,
error report, export). `repository.import` and `repository.export` guard every route; there is
no project."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, require_permission
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ValidationAppError
from app.core.rate_limit import limiter
from app.core.responses import envelope
from app.services import import_export_service as ies
from app.services import import_template_service as templates
from app.services import repository_export_service as exports
from app.services import repository_import_service as imports

settings = get_settings()
router = APIRouter(prefix="/repository", tags=["repository-import-export"])
KIND = imports.KIND


def _actor(ctx: SessionContext) -> ies.Actor:
    return ies.Actor(ctx.tenant_id, ctx.user_id, ctx.role_code, frozenset(ctx.permissions))


async def _read_upload(file: UploadFile) -> bytes:
    raw = await file.read(settings.import_file_max_bytes + 1)
    if len(raw) > settings.import_file_max_bytes:
        limit_mb = settings.import_file_max_bytes // (1024 * 1024)
        raise ValidationAppError(f"The file is larger than the {limit_mb} MB import limit")
    return raw


# --- import ----------------------------------------------------------------------------------


def _disposition(fmt: str) -> str:
    return f'attachment; filename="{templates.template_filename(KIND, fmt)}"'


@router.get("/import-template.xlsx")
def template_xlsx(
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> Response:
    return Response(
        templates.build_xlsx(db, ctx.tenant_id, KIND),
        media_type=templates.XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": _disposition("xlsx")},
    )


@router.get("/import-template.csv")
def template_csv(
    ctx: SessionContext = Depends(require_permission("repository.import")),
) -> PlainTextResponse:
    return PlainTextResponse(
        templates.build_csv(KIND),
        media_type=templates.CSV_MEDIA_TYPE,
        headers={"Content-Disposition": _disposition("csv")},
    )


@router.post("/import/preview")
@limiter.limit("10/minute")
async def preview(
    request: Request,
    file: UploadFile,
    column_map: str | None = Form(default=None),
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> dict:
    """Parse and validate the file without writing anything; returns the preview and a token
    (about 30 minutes) for the commit. `column_map` is an optional JSON object mapping a header
    of the file to a field key, for headers the automatic match did not recognise."""
    raw = await _read_upload(file)
    return envelope(imports.create_preview(db, _actor(ctx), file.filename, raw, column_map))


@router.get("/import/preview/{token}/rows")
def preview_rows(
    token: str,
    status: Literal["all", "valid", "warning", "error", "issues"] = Query(default="all"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        imports.preview_rows(db, _actor(ctx), token, status=status, offset=offset, limit=limit)
    )


@router.get("/import/preview/{token}/errors.csv")
def preview_errors(
    token: str,
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    return PlainTextResponse(
        imports.preview_error_report(db, _actor(ctx), token),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="import-preview-issues.csv"'},
    )


class CommitRequest(BaseModel):
    token: str
    mode: Literal["all_or_nothing", "skip_invalid"] = "all_or_nothing"
    # Rows whose id is an existing repository test case: update them (needs repository.edit).
    update_existing: bool = False
    # Rows whose title is already used in the same place: leave them out.
    skip_duplicates: bool = False


@router.post("/import/commit")
@limiter.limit("10/minute")
def commit(
    request: Request,
    body: CommitRequest,
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> dict:
    options = imports.Options(body.mode, body.update_existing, body.skip_duplicates)
    return envelope(imports.commit(db, _actor(ctx), body.token, options))


@router.get("/import/status/{job_id}")
def import_status(
    job_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(imports.get_job_status(db, _actor(ctx), job_id))


@router.get("/import/history")
def import_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(imports.list_history(db, _actor(ctx), page=page, page_size=page_size))


@router.get("/import/history/{history_id}/errors.csv")
def import_history_errors(
    history_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.import")),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    return PlainTextResponse(
        imports.history_error_report(db, _actor(ctx), history_id),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="import-errors.csv"'},
    )


# --- export ----------------------------------------------------------------------------------


class ExportFilters(BaseModel):
    search: str | None = Field(default=None, max_length=200)
    domain_id: UUID | None = None
    product_id: UUID | None = None
    module_id: UUID | None = None
    unclassified: bool = False
    status: Literal["draft", "ready_for_review", "approved", "deprecated"] | None = None
    priority: str | None = Field(default=None, max_length=64)
    test_type: str | None = Field(default=None, max_length=64)
    automation_status: str | None = Field(default=None, max_length=64)
    source: Literal["global", "own"] | None = None
    archived: bool = False


class ExportRequest(BaseModel):
    format: Literal["xlsx", "csv"] = "xlsx"
    # The list's filters ("export what I see"), or a chosen set of test cases (at most 5000).
    filters: ExportFilters = Field(default_factory=ExportFilters)
    test_case_ids: list[UUID] | None = None


@router.post("/export")
@limiter.limit("10/minute")
def request_export(
    request: Request,
    body: ExportRequest,
    ctx: SessionContext = Depends(require_permission("repository.export")),
    db: Session = Depends(get_db),
) -> dict:
    """Starts an export and answers with its history row. A small export is already
    `succeeded` and can be downloaded at once; a large one is queued (`async`): poll
    `/export/{id}` until `succeeded`."""
    result = exports.request_export(
        db,
        _actor(ctx),
        body.format,
        body.filters.model_dump(exclude_none=True),
        body.test_case_ids,
    )
    return envelope(result)


@router.get("/export/history")
def export_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: SessionContext = Depends(require_permission("repository.export")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(exports.list_history(db, _actor(ctx), page=page, page_size=page_size))


@router.get("/export/{export_id}")
def export_status(
    export_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.export")),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(exports.get_status(db, _actor(ctx), export_id))


@router.get("/export/{export_id}/download")
def export_download(
    export_id: UUID,
    ctx: SessionContext = Depends(require_permission("repository.export")),
    db: Session = Depends(get_db),
) -> Response:
    contents, filename, media = exports.download(db, _actor(ctx), export_id)
    return Response(
        contents,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
