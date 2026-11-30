"""ADR-163: the platform-owned global test case library.

Two audiences, kept apart:

* **Platform Admin** (`/platform/global-library`): creates, edits, publishes and retires
  cases. Every function here starts with `set_platform_context(db)`; without it the database
  refuses the write and hides drafts.
* **Tenant** (`/repository/global`): reads published cases of its entitled plan. These
  functions never call `set_platform_context`, so row-level security shows them published
  content only, whatever the query says.

A published version is immutable (database trigger). Changing a published case opens a new
draft version (number + 1); publishing it makes it the current one and keeps the older
versions for history.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.db import set_platform_context
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models.global_library import (
    GlobalTestCase,
    GlobalTestCaseVersion,
    GlobalTestCaseVersionStep,
)
from app.schemas.global_library import (
    FacetCount,
    GlobalCaseCreateRequest,
    GlobalCaseDetail,
    GlobalCaseListResponse,
    GlobalCaseSummary,
    GlobalCaseUpdateRequest,
    GlobalFacets,
    GlobalStepOut,
    GlobalVersionOut,
    ModuleFacet,
    ProductFacet,
)
from app.services import plan_limits
from app.services.platform_audit_service import record_platform_event

CONTENT_FIELDS = (
    "title",
    "description",
    "priority",
    "test_type",
    "severity",
    "automation_status",
    "environment",
    "requirement_ref",
    "scenario_id",
    "scenario_description",
    "prerequisite",
    "test_data",
    "postconditions",
    "expected_result",
)
POSITION_FIELDS = ("domain", "product", "sub_product", "module", "submodule")
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
_SORTS: dict[str, Any] = {
    "updated": GlobalTestCase.updated_at.desc(),
    "id": GlobalTestCase.display_seq.asc(),
    "domain": GlobalTestCase.domain.asc(),
}


# --- helpers ---------------------------------------------------------------------------


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _steps_of(db: Session, version_id: UUID) -> list[GlobalStepOut]:
    rows = (
        db.execute(
            select(GlobalTestCaseVersionStep)
            .where(GlobalTestCaseVersionStep.global_version_id == version_id)
            .order_by(GlobalTestCaseVersionStep.step_number)
        )
        .scalars()
        .all()
    )
    return [
        GlobalStepOut(
            step_number=s.step_number, action=s.action, expected=s.expected, test_data=s.test_data
        )
        for s in rows
    ]


def _version_out(db: Session, v: GlobalTestCaseVersion) -> GlobalVersionOut:
    return GlobalVersionOut(
        id=v.id,
        version_number=v.version_number,
        status=v.status,
        steps=_steps_of(db, v.id),
        created_at=v.created_at,
        published_at=v.published_at,
        **{f: getattr(v, f) for f in CONTENT_FIELDS},
    )


def _write_steps(db: Session, version_id: UUID, steps: list) -> None:
    for number, step in enumerate(steps, start=1):
        db.add(
            GlobalTestCaseVersionStep(
                global_version_id=version_id,
                step_number=number,
                action=step.action.strip(),
                expected=step.expected.strip(),
                test_data=step.test_data,
            )
        )
    db.flush()


def _lock_case(db: Session, case_id: UUID) -> GlobalTestCase:
    case = db.execute(
        select(GlobalTestCase).where(GlobalTestCase.id == case_id).with_for_update()
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Global test case not found")
    return case


def _versions(db: Session, case_id: UUID) -> list[GlobalTestCaseVersion]:
    return list(
        db.execute(
            select(GlobalTestCaseVersion)
            .where(GlobalTestCaseVersion.global_test_case_id == case_id)
            .order_by(GlobalTestCaseVersion.version_number.desc())
        )
        .scalars()
        .all()
    )


def _audit(db: Session, admin_id: UUID, event: str, case: GlobalTestCase, version: int) -> None:
    record_platform_event(
        db,
        event,
        actor_admin_id=admin_id,
        details={"target": case.display_id, "version": version},
    )


def _detail(db: Session, case: GlobalTestCase, *, platform: bool) -> GlobalCaseDetail:
    versions = _versions(db, case.id)
    current = next((v for v in versions if v.id == case.current_version_id), None)
    draft = next((v for v in versions if v.status == "draft"), None) if platform else None
    return GlobalCaseDetail(
        id=case.id,
        display_id=case.display_id,
        status=case.status,
        domain=case.domain,
        product=case.product,
        sub_product=case.sub_product,
        module=case.module,
        submodule=case.submodule,
        current_version=_version_out(db, current) if current else None,
        draft_version=_version_out(db, draft) if draft else None,
        versions=[_version_out(db, v) for v in versions if v.status == "published"]
        if platform
        else [],
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


# --- Platform Admin ----------------------------------------------------------------------


def create_case(db: Session, admin_id: UUID, req: GlobalCaseCreateRequest) -> GlobalCaseDetail:
    set_platform_context(db)
    seq = db.execute(text("SELECT nextval('global_test_case_seq')")).scalar_one()
    case = GlobalTestCase(
        display_seq=seq,
        display_id=f"GTC_{seq:06d}",
        status="draft",
        created_by=admin_id,
        **{f: getattr(req, f) for f in POSITION_FIELDS},
    )
    db.add(case)
    db.flush()
    version = GlobalTestCaseVersion(
        global_test_case_id=case.id,
        version_number=1,
        status="draft",
        created_by=admin_id,
        **{f: getattr(req, f) for f in CONTENT_FIELDS},
    )
    db.add(version)
    db.flush()
    _write_steps(db, version.id, req.steps)
    _audit(db, admin_id, "global_library.case_created", case, 1)
    db.commit()
    set_platform_context(db)
    return _detail(db, case, platform=True)


def update_case(
    db: Session, admin_id: UUID, case_id: UUID, req: GlobalCaseUpdateRequest
) -> GlobalCaseDetail:
    set_platform_context(db)
    case = _lock_case(db, case_id)
    if case.status == "retired":
        raise ConflictError("A retired case cannot be edited. Restore it first.")
    changes = req.model_dump(exclude_unset=True)
    if not changes:
        raise ValidationAppError("Nothing to change")
    if "domain" in changes:
        domain = (changes["domain"] or "").strip()
        if not domain:
            raise ValidationAppError("Domain is required")
        changes["domain"] = domain
    for field in ("title", "priority"):
        if field in changes and changes[field] is None:
            raise ValidationAppError(f"{field} cannot be empty")

    versions = _versions(db, case.id)
    draft = next((v for v in versions if v.status == "draft"), None)
    if draft is None:
        latest = versions[0]  # a case always has a version
        draft = GlobalTestCaseVersion(
            global_test_case_id=case.id,
            version_number=latest.version_number + 1,
            status="draft",
            created_by=admin_id,
            **{f: getattr(latest, f) for f in CONTENT_FIELDS},
        )
        db.add(draft)
        db.flush()
        _write_steps(db, draft.id, _steps_of(db, latest.id))
    for field in CONTENT_FIELDS:
        if field in changes and field != "steps":
            setattr(draft, field, changes[field])
    for field in POSITION_FIELDS:
        if field in changes:
            value = changes[field]
            setattr(case, field, value.strip() or None if isinstance(value, str) else value)
    if "steps" in changes and changes["steps"] is not None:
        db.execute(
            delete(GlobalTestCaseVersionStep).where(
                GlobalTestCaseVersionStep.global_version_id == draft.id
            )
        )
        _write_steps(db, draft.id, req.steps or [])
    case.updated_at = datetime.now(UTC)
    _audit(db, admin_id, "global_library.case_updated", case, draft.version_number)
    db.commit()
    set_platform_context(db)
    return _detail(db, case, platform=True)


def publish_case(db: Session, admin_id: UUID, case_id: UUID) -> GlobalCaseDetail:
    set_platform_context(db)
    case = _lock_case(db, case_id)
    if case.status == "retired":
        raise ConflictError("A retired case cannot be published. Restore it first.")
    draft = db.execute(
        select(GlobalTestCaseVersion).where(
            GlobalTestCaseVersion.global_test_case_id == case.id,
            GlobalTestCaseVersion.status == "draft",
        )
    ).scalar_one_or_none()
    if draft is None:
        raise ConflictError("There is no draft version to publish")
    step_count = db.execute(
        select(func.count(GlobalTestCaseVersionStep.id)).where(
            GlobalTestCaseVersionStep.global_version_id == draft.id
        )
    ).scalar_one()
    if step_count == 0:
        raise ValidationAppError("A test case needs at least one step")
    draft.status = "published"
    draft.published_at = datetime.now(UTC)
    draft.published_by = admin_id
    case.current_version_id = draft.id
    case.status = "published"
    case.updated_at = datetime.now(UTC)
    _audit(db, admin_id, "global_library.case_published", case, draft.version_number)
    db.commit()
    set_platform_context(db)
    return _detail(db, case, platform=True)


def set_retired(db: Session, admin_id: UUID, case_id: UUID, retired: bool) -> GlobalCaseDetail:
    set_platform_context(db)
    case = _lock_case(db, case_id)
    if retired:
        if case.status != "published":
            raise ConflictError("Only a published case can be retired")
        case.status = "retired"
        event = "global_library.case_retired"
    else:
        if case.status != "retired":
            raise ConflictError("Only a retired case can be restored")
        case.status = "published"
        event = "global_library.case_restored"
    case.updated_at = datetime.now(UTC)
    current = next(v for v in _versions(db, case.id) if v.id == case.current_version_id)
    _audit(db, admin_id, event, case, current.version_number)
    db.commit()
    set_platform_context(db)
    return _detail(db, case, platform=True)


def get_case_admin(db: Session, case_id: UUID) -> GlobalCaseDetail:
    set_platform_context(db)
    case = db.execute(
        select(GlobalTestCase).where(GlobalTestCase.id == case_id)
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Global test case not found")
    return _detail(db, case, platform=True)


# --- listing (both audiences) --------------------------------------------------------------


def _list(
    db: Session,
    *,
    platform: bool,
    search: str | None,
    domain: str | None,
    product: str | None,
    module: str | None,
    priority: str | None,
    test_type: str | None,
    status: str | None,
    sort: str,
    page: int,
    page_size: int,
) -> GlobalCaseListResponse:
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    page = max(page, 1)
    # A draft has no current version; the list shows the newest version's content instead.
    shown = (
        select(
            GlobalTestCaseVersion.global_test_case_id.label("case_id"),
            func.max(GlobalTestCaseVersion.version_number).label("n"),
        )
        .group_by(GlobalTestCaseVersion.global_test_case_id)
        .subquery()
        if platform
        else None
    )
    stmt = select(GlobalTestCase, GlobalTestCaseVersion)
    if platform:
        assert shown is not None
        stmt = stmt.join(shown, shown.c.case_id == GlobalTestCase.id).join(
            GlobalTestCaseVersion,
            (GlobalTestCaseVersion.global_test_case_id == GlobalTestCase.id)
            & (GlobalTestCaseVersion.version_number == shown.c.n),
        )
    else:
        stmt = stmt.join(
            GlobalTestCaseVersion, GlobalTestCaseVersion.id == GlobalTestCase.current_version_id
        ).where(GlobalTestCase.status == "published")
    if status and platform:
        stmt = stmt.where(GlobalTestCase.status == status)
    if domain:
        stmt = stmt.where(func.lower(GlobalTestCase.domain) == domain.strip().lower())
    if product:
        stmt = stmt.where(func.lower(GlobalTestCase.product) == product.strip().lower())
    if module:
        stmt = stmt.where(func.lower(GlobalTestCase.module) == module.strip().lower())
    if priority:
        stmt = stmt.where(GlobalTestCaseVersion.priority == priority)
    if test_type:
        stmt = stmt.where(GlobalTestCaseVersion.test_type == test_type)
    if search and search.strip():
        like = _like(search.strip())
        stmt = stmt.where(
            or_(
                GlobalTestCase.display_id.ilike(like, escape="\\"),
                GlobalTestCaseVersion.title.ilike(like, escape="\\"),
                GlobalTestCase.domain.ilike(like, escape="\\"),
                GlobalTestCase.product.ilike(like, escape="\\"),
                GlobalTestCase.module.ilike(like, escape="\\"),
            )
        )
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    order = _SORTS.get(sort)
    if order is None:
        raise ValidationAppError("Unknown sort")
    rows = db.execute(
        stmt.order_by(order, GlobalTestCase.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    counts: dict[UUID, int] = {}
    if rows:
        step_rows = db.execute(
            select(
                GlobalTestCaseVersionStep.global_version_id,
                func.count(GlobalTestCaseVersionStep.id),
            )
            .where(GlobalTestCaseVersionStep.global_version_id.in_([v.id for _, v in rows]))
            .group_by(GlobalTestCaseVersionStep.global_version_id)
        ).all()
        counts = {version_id: n for version_id, n in step_rows}
    items = [
        GlobalCaseSummary(
            id=c.id,
            display_id=c.display_id,
            status=c.status,
            domain=c.domain,
            product=c.product,
            sub_product=c.sub_product,
            module=c.module,
            submodule=c.submodule,
            title=v.title,
            priority=v.priority,
            test_type=v.test_type,
            severity=v.severity,
            automation_status=v.automation_status,
            version_number=v.version_number,
            step_count=counts.get(v.id, 0),
            updated_at=c.updated_at,
        )
        for c, v in rows
    ]
    return GlobalCaseListResponse(items=items, total=total, page=page, page_size=page_size)


def list_cases_admin(db: Session, **filters) -> GlobalCaseListResponse:  # type: ignore[no-untyped-def]
    set_platform_context(db)
    return _list(db, platform=True, **filters)


# --- tenant side ---------------------------------------------------------------------------


def list_published(db: Session, tenant_id: UUID, **filters) -> GlobalCaseListResponse:  # type: ignore[no-untyped-def]
    plan_limits.require_global_library(db, tenant_id)
    filters.pop("status", None)
    return _list(db, platform=False, status=None, **filters)


def get_published(db: Session, tenant_id: UUID, case_id: UUID) -> GlobalCaseDetail:
    plan_limits.require_global_library(db, tenant_id)
    case = db.execute(
        select(GlobalTestCase).where(
            GlobalTestCase.id == case_id, GlobalTestCase.status == "published"
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Global test case not found")
    return _detail(db, case, platform=False)


def facets(db: Session, tenant_id: UUID) -> GlobalFacets:
    plan_limits.require_global_library(db, tenant_id)
    base = (
        select(GlobalTestCase, GlobalTestCaseVersion)
        .join(GlobalTestCaseVersion, GlobalTestCaseVersion.id == GlobalTestCase.current_version_id)
        .where(GlobalTestCase.status == "published")
        .subquery()
    )
    c = base.c

    def counted(*columns):  # type: ignore[no-untyped-def]
        return db.execute(
            select(*columns, func.count()).group_by(*columns).order_by(*columns)
        ).all()

    domains = db.execute(
        select(c.domain, func.count()).select_from(base).group_by(c.domain).order_by(c.domain)
    ).all()
    products = db.execute(
        select(c.domain, c.product, func.count())
        .select_from(base)
        .where(c.product.is_not(None))
        .group_by(c.domain, c.product)
        .order_by(c.domain, c.product)
    ).all()
    modules = db.execute(
        select(c.domain, c.product, c.module, func.count())
        .select_from(base)
        .where(c.module.is_not(None))
        .group_by(c.domain, c.product, c.module)
        .order_by(c.domain, c.product, c.module)
    ).all()
    priorities = db.execute(
        select(c.priority, func.count()).select_from(base).group_by(c.priority)
    ).all()
    types = db.execute(
        select(c.test_type, func.count())
        .select_from(base)
        .where(c.test_type.is_not(None))
        .group_by(c.test_type)
        .order_by(c.test_type)
    ).all()
    return GlobalFacets(
        domains=[FacetCount(name=d, count=n) for d, n in domains],
        products=[ProductFacet(domain=d, name=p, count=n) for d, p, n in products],
        modules=[ModuleFacet(domain=d, product=p, name=m, count=n) for d, p, m, n in modules],
        priorities=[FacetCount(name=p, count=n) for p, n in priorities],
        test_types=[FacetCount(name=t, count=n) for t, n in types],
    )
