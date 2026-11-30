"""ADR-166: export of repository test cases to Excel or CSV.

The columns are the repository import template's, so an exported file imports again (the
position goes out as Domain, Product, Sub-product and a Module path). The rows are either
"what the list shows" (the list's own filters, `case_filter_stmt`) or a chosen set of ids.
Every export is recorded in `repository_export_jobs` and its file kept for a few days in the
configured storage; above `import_async_threshold` rows it is built by the background worker.

Authorization is `repository.export`. A file is downloaded only by whoever made it, or an
Admin. Text cells starting with = + - @ get a leading quote (spreadsheet formula injection);
the importer reads it back off.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.import_columns import COLUMNS_BY_KIND
from app.core.import_steps import format_steps
from app.core.storage import get_storage_backend
from app.core.xlsx_report import XLSX_MEDIA_TYPE, SheetSpec, build_workbook
from app.models.background_job import BackgroundJob
from app.models.identity import User
from app.models.repository import RepoDomain, RepoModule, RepoProduct
from app.models.repository_io import RepositoryExportJob
from app.models.test_case import TestCase, TestCaseVersion
from app.services import export_common, job_service
from app.services import import_export_service as ies
from app.services import repository_service as repo
from app.services import test_case_service as tcs

settings = get_settings()

JOB_TYPE = "repository_export"
RETENTION_DAYS = 7
SHEET = "Repository Test Cases"
FORMATS = ("xlsx", "csv")
MAX_SELECTED = 5000
_STATUS_LABEL = {
    "draft": "Draft",
    "ready_for_review": "Ready for Review",
    "approved": "Approved",
    "deprecated": "Deprecated",
}
FILTER_KEYS = (
    "search",
    "domain_id",
    "product_id",
    "module_id",
    "unclassified",
    "status",
    "priority",
    "test_type",
    "automation_status",
    "source",
    "archived",
)


def _require(actor: ies.Actor) -> None:
    if "repository.export" not in actor.permissions:
        raise ForbiddenError("Missing permission: repository.export")


def _clean_filters(filters: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in FILTER_KEYS:
        value = (filters or {}).get(key)
        if value in (None, "", False):
            continue
        out[key] = str(value) if key.endswith("_id") else value
    return out


def _filter_kwargs(filters: dict[str, Any]) -> dict[str, Any]:
    kwargs = dict(filters)
    for key in ("domain_id", "product_id", "module_id"):
        if key in kwargs:
            kwargs[key] = UUID(kwargs[key])
    return kwargs


def _path_of(nodes: dict[UUID, Any], node_id: UUID | None) -> list[str]:
    names: list[str] = []
    seen: set[UUID] = set()
    while node_id is not None and node_id in nodes and node_id not in seen:
        seen.add(node_id)
        node = nodes[node_id]
        names.append(node.name)
        node_id = node.parent_id
    return list(reversed(names))


def build_data(
    db: Session, tenant_id: UUID, filters: dict[str, Any], ids: list[UUID] | None
) -> export_common.ExportData:
    if ids is not None:
        stmt = (
            select(TestCase)
            .where(
                TestCase.tenant_id == tenant_id,
                TestCase.scope == "repository",
                TestCase.id.in_(ids),
            )
            .execution_options(**repo._OPT)
        )
    else:
        stmt = repo.case_filter_stmt(db, tenant_id, **_filter_kwargs(filters))
    cases = list(
        db.execute(
            stmt.order_by(TestCase.display_seq, TestCase.id).limit(
                export_common.EXPORT_MAX_ROWS + 1
            )
        )
        .scalars()
        .all()
    )
    truncated = len(cases) > export_common.EXPORT_MAX_ROWS
    cases = cases[: export_common.EXPORT_MAX_ROWS]

    columns = list(COLUMNS_BY_KIND["repository_case"])
    data = export_common.ExportData(headers=[c.header for c in columns], truncated=truncated)
    domains = {
        d.id: d
        for d in db.execute(select(RepoDomain).where(RepoDomain.tenant_id == tenant_id)).scalars()
    }
    products = {
        p.id: p
        for p in db.execute(select(RepoProduct).where(RepoProduct.tenant_id == tenant_id)).scalars()
    }
    modules = {
        m.id: m
        for m in db.execute(select(RepoModule).where(RepoModule.tenant_id == tenant_id)).scalars()
    }
    creators = {
        u.id: u.name for u in db.execute(select(User).where(User.tenant_id == tenant_id)).scalars()
    }
    for start in range(0, len(cases), export_common.EXPORT_CHUNK):
        chunk = cases[start : start + export_common.EXPORT_CHUNK]
        versions = {
            v.id: v
            for v in db.execute(
                select(TestCaseVersion).where(
                    TestCaseVersion.id.in_([c.current_version_id for c in chunk])
                )
            ).scalars()
        }
        steps = {v_id: tcs._steps_for_version(db, v_id) for v_id in versions}
        for case in chunk:
            version = versions[case.current_version_id]  # type: ignore[index]
            product_path = _path_of(products, case.repo_product_id)
            module_path = _path_of(modules, case.repo_module_id)
            values = {
                "display_id": case.display_id or "",
                "domain": domains[case.repo_domain_id].name
                if case.repo_domain_id in domains
                else "",
                "product": product_path[0] if product_path else "",
                "sub_product": "/".join(product_path[1:]),
                "requirement_ref": case.requirement_ref or "",
                "module": "/".join(module_path),
                "title": case.title,
                "description": version.description,
                "test_type": case.test_type or "",
                "priority": case.priority,
                "severity": case.severity or "",
                "automation_status": case.automation_status or "",
                "environment": case.environment or "",
                "preconditions": version.prerequisite or "",
                "test_data": version.test_data or "",
                "steps": format_steps(
                    [(s.action, s.test_data, s.expected) for s in steps[version.id]]
                ),
                "expected_result": version.expected_result or "",
                "postconditions": version.postconditions or "",
                "actual_result": "",
                "execution_status": "",
                "linked_defects": "",
                "created_by": creators.get(case.created_by, ""),
                "executed_by": "",
                "last_executed_at": "",
                "attachments": "",
                "status": _STATUS_LABEL.get(case.status, case.status),
                "scenario_id": version.scenario_id or "",
                "scenario_description": version.scenario_description or "",
            }
            data.rows.append([export_common.safe_text(values.get(c.key, "")) for c in columns])
    return data


def _render(data: export_common.ExportData, fmt: str) -> tuple[bytes, str]:
    if fmt == "csv":
        return export_common.to_csv(data).encode("utf-8-sig"), "text/csv; charset=utf-8"
    return build_workbook([SheetSpec(SHEET, data.headers, data.rows)]), XLSX_MEDIA_TYPE


def _filename(fmt: str) -> str:
    return f"repository-test-cases-{datetime.now(UTC):%Y%m%d-%H%M%S}.{fmt}"


def _out(row: RepositoryExportJob, user_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "format": row.format,
        "scope": row.scope,
        "filters": row.filters,
        "row_count": row.row_count,
        "status": row.status,
        "error": row.error,
        "filename": row.filename,
        "size_bytes": row.size_bytes,
        "downloadable": row.status == "succeeded" and bool(row.storage_ref),
        "user_id": str(row.user_id),
        "user_name": user_name,
        "created_at": row.created_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def _expire_old(db: Session, tenant_id: UUID) -> None:
    """Files older than the retention period are deleted; the history row stays."""
    cutoff = datetime.now(UTC) - timedelta(days=RETENTION_DAYS)
    old = (
        db.execute(
            select(RepositoryExportJob).where(
                RepositoryExportJob.tenant_id == tenant_id,
                RepositoryExportJob.storage_ref.is_not(None),
                RepositoryExportJob.finished_at < cutoff,
            )
        )
        .scalars()
        .all()
    )
    storage = get_storage_backend()
    for row in old:
        try:
            storage.delete(row.storage_ref)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001 -- a missing file must not block a new export
            pass
        row.storage_ref = None


def _generate(db: Session, row: RepositoryExportJob) -> None:
    """Builds the file of an export row and stores it (the caller commits)."""
    ids = [UUID(i) for i in row.filters.get("ids", [])] if row.scope == "selected" else None
    data = build_data(db, row.tenant_id, row.filters, ids)
    contents, _ = _render(data, row.format)
    key = f"tenants/{row.tenant_id}/repository-exports/{uuid4()}.{row.format}"
    row.storage_ref = get_storage_backend().save(key, contents)
    row.size_bytes = len(contents)
    row.row_count = len(data.rows)
    row.filename = row.filename or _filename(row.format)
    row.status = "succeeded"
    row.finished_at = datetime.now(UTC)


def request_export(
    db: Session,
    actor: ies.Actor,
    fmt: str,
    filters: dict[str, Any] | None,
    ids: list[UUID] | None,
) -> dict[str, Any]:
    _require(actor)
    if fmt not in FORMATS:
        raise ValidationAppError("format must be 'xlsx' or 'csv'")
    if ids is not None and len(ids) > MAX_SELECTED:
        raise ValidationAppError(f"Select at most {MAX_SELECTED} test cases, or export by filter")
    if ids is not None and not ids:
        raise ValidationAppError("No test cases selected")
    clean = _clean_filters(filters)
    if ids is not None:
        clean = {"ids": [str(i) for i in dict.fromkeys(ids)]}
    if ids is not None:
        count = db.execute(
            select(func.count(TestCase.id))
            .where(
                TestCase.tenant_id == actor.tenant_id,
                TestCase.scope == "repository",
                TestCase.id.in_(ids),
            )
            .execution_options(**repo._OPT)
        ).scalar_one()
    else:
        stmt = repo.case_filter_stmt(db, actor.tenant_id, **_filter_kwargs(clean))
        count = db.execute(
            select(func.count()).select_from(stmt.subquery()).execution_options(**repo._OPT)
        ).scalar_one()
    if count == 0:
        raise ValidationAppError("There are no test cases to export")
    _expire_old(db, actor.tenant_id)
    row = RepositoryExportJob(
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        format=fmt,
        scope="selected" if ids is not None else "filtered",
        filters=clean,
        row_count=min(count, export_common.EXPORT_MAX_ROWS),
        status="running",
        filename=_filename(fmt),
    )
    db.add(row)
    db.flush()
    if count > settings.import_async_threshold:
        row.status = "queued"
        job = job_service.enqueue(
            db,
            actor.tenant_id,
            actor.user_id,
            JOB_TYPE,
            {"export_id": str(row.id), "actor_user_id": str(actor.user_id)},
        )
        set_tenant_context(db, str(actor.tenant_id))  # `enqueue` committed
        row.background_job_id = job.id
        db.commit()
        return {**_out(row), "async": True}
    try:
        _generate(db, row)
        db.commit()
    except Exception as exc:
        db.rollback()
        set_tenant_context(db, str(actor.tenant_id))
        if isinstance(exc, AppError):
            raise
        raise
    return {**_out(row), "async": False}


def run_export_job(db: Session, job: BackgroundJob) -> dict[str, Any]:
    """Worker side (`job_service.run_job`)."""
    row = db.execute(
        select(RepositoryExportJob).where(
            RepositoryExportJob.tenant_id == job.tenant_id,
            RepositoryExportJob.id == UUID(job.payload["export_id"]),
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Export not found")
    try:
        row.status = "running"
        _generate(db, row)
        db.commit()
    except Exception as exc:
        db.rollback()
        set_tenant_context(db, str(job.tenant_id))
        failed = db.execute(
            select(RepositoryExportJob).where(
                RepositoryExportJob.tenant_id == job.tenant_id, RepositoryExportJob.id == row.id
            )
        ).scalar_one()
        failed.status = "failed"
        failed.error = exc.message if isinstance(exc, AppError) else str(exc)
        failed.finished_at = datetime.now(UTC)
        db.commit()
        raise
    return {"export_id": str(row.id), "row_count": row.row_count}


def _get(db: Session, actor: ies.Actor, export_id: UUID) -> RepositoryExportJob:
    row = db.execute(
        select(RepositoryExportJob).where(
            RepositoryExportJob.tenant_id == actor.tenant_id, RepositoryExportJob.id == export_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Export not found")
    return row


def get_status(db: Session, actor: ies.Actor, export_id: UUID) -> dict[str, Any]:
    _require(actor)
    return _out(_get(db, actor, export_id))


def download(db: Session, actor: ies.Actor, export_id: UUID) -> tuple[bytes, str, str]:
    """The file, its name and media type. Only the person who exported it, or an Admin."""
    _require(actor)
    row = _get(db, actor, export_id)
    if row.user_id != actor.user_id and actor.role_code != "admin":
        raise NotFoundError("Export not found")
    if row.status != "succeeded":
        raise ForbiddenError("The export is not ready yet")
    if not row.storage_ref:
        raise NotFoundError("This export file has expired. Export again.")
    set_tenant_context(db, str(actor.tenant_id))
    contents = get_storage_backend().read(row.storage_ref)
    media = XLSX_MEDIA_TYPE if row.format == "xlsx" else "text/csv; charset=utf-8"
    return contents, row.filename or _filename(row.format), media


def list_history(db: Session, actor: ies.Actor, *, page: int, page_size: int) -> dict[str, Any]:
    _require(actor)
    page_size = min(max(page_size, 1), 100)
    total = db.execute(
        select(func.count(RepositoryExportJob.id)).where(
            RepositoryExportJob.tenant_id == actor.tenant_id
        )
    ).scalar_one()
    rows = db.execute(
        select(RepositoryExportJob, User.name)
        .outerjoin(User, User.id == RepositoryExportJob.user_id)
        .where(RepositoryExportJob.tenant_id == actor.tenant_id)
        .order_by(RepositoryExportJob.created_at.desc())
        .offset((max(page, 1) - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_out(r, name) for r, name in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
