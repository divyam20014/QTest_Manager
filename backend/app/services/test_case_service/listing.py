"""Listing, filtering, sorting and paging test cases, one case, linked requirements, executions and
the field catalogue."""

from typing import Any
from uuid import UUID

from sqlalchemy import case as sql_case
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import pagination
from app.core.db import set_tenant_context
from app.core.errors import (
    ValidationAppError,
)
from app.core.field_standards import (
    AUTOMATION_STATUSES,
    DEFAULT_VISIBLE_TEST_CASE_FIELDS,
    EXECUTION_STATUS_BY_RUN_CASE_STATUS,
    EXECUTION_STATUSES,
    NOT_RUN,
    TEST_CASE_FIELDS,
)
from app.models.defect import Defect
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project, ProjectMember
from app.models.requirement import Requirement, RequirementTestCaseLink
from app.models.test_case import TestCase, TestCaseVersion
from app.models.test_module import TestModule
from app.schemas.test_case import (
    FieldSpecOut,
    LinkedDefectOut,
    TestCaseExecutionListResponse,
    TestCaseExecutionOut,
    TestCaseFieldCatalogOut,
)
from app.services import (
    lookups,
    requirement_links,
    tester_visibility,
)
from app.services.test_case_service.common import (
    DEFAULT_PAGE_SIZE,
    EXECUTION_HISTORY_MAX_PAGE_SIZE,
    EXECUTION_SORTS,
    MAX_PAGE_SIZE,
    NULLABLE_SORTS,
    SORTABLE_FIELDS,
    _authorize_case_access,
    _get_project_or_404,
    _get_test_case_or_404,
    _require_project_access,
)
from app.services.test_case_service.serialise import (
    _latest_exec_select,
    execution_status_label,
)


def _like_pattern(term: str) -> str:
    """`%term%` with the LIKE wildcards in the user's text escaped (so a search for
    TC_0001 does not treat the underscore as 'any character')."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _filter_sort_page(
    db: Session,
    query,  # a `select(TestCase)` already restricted to the projects the caller may see
    *,
    tenant_id: UUID,
    search: str | None,
    priority: str | None,
    status: str | None,
    assignee_id: UUID | None,
    module_id: UUID | None,
    sort: str,
    page: int,
    page_size: int,
    quarantined: str | None = None,
    cursor: str | None = None,
    include_total: bool = True,
    test_type: str | None = None,
    severity: str | None = None,
    automation_status: str | None = None,
    environment: str | None = None,
    execution_status: str | None = None,
    executed_by: UUID | None = None,
) -> tuple[list[TestCase], int, str | None]:
    """The filters, sorting and paging shared by the per-project and the
    tenant-wide listings, so the two can never disagree about what a filter
    means.

    `search` (ADR-116) matches the Test Case ID, title, requirement reference or
    module name (case-insensitive substring, served by the trigram indexes).

    `cursor` (ADR-113) switches to keyset paging: only `sort=created_at` /
    `-created_at` is supported, `page` is ignored, and the third return value is
    the cursor of the next page (None on the last page, or in offset mode).
    `include_total=False` skips the COUNT and returns -1 as the total."""
    if search:
        pattern = _like_pattern(search.strip())
        query = query.where(
            or_(
                TestCase.title.ilike(pattern, escape="\\"),
                TestCase.display_id.ilike(pattern, escape="\\"),
                TestCase.requirement_ref.ilike(pattern, escape="\\"),
                TestCase.module_id.in_(
                    select(TestModule.id).where(TestModule.name.ilike(pattern, escape="\\"))
                ),
            )
        )
    if priority:
        query = query.where(TestCase.priority == priority)
    if status:
        query = query.where(TestCase.status == status)
    if assignee_id:
        query = query.where(TestCase.assignee_id == assignee_id)
    if module_id:
        query = query.where(TestCase.module_id == module_id)
    if test_type:
        query = query.where(TestCase.test_type == test_type)
    if severity:
        query = query.where(TestCase.severity == severity)
    if automation_status:
        query = query.where(TestCase.automation_status == automation_status)
    if environment:
        query = query.where(func.lower(TestCase.environment) == environment.strip().lower())
    if quarantined == "only":
        query = query.where(TestCase.quarantined.is_(True))
    elif quarantined == "exclude":
        query = query.where(TestCase.quarantined.is_(False))

    sort_key = sort.lstrip("-")
    needs_latest = (
        execution_status is not None or executed_by is not None or sort_key in EXECUTION_SORTS
    )
    latest = None
    if needs_latest:
        latest = _latest_exec_select(tenant_id).subquery("latest_exec")
        query = query.outerjoin(latest, latest.c.test_case_id == TestCase.id)
        if execution_status == NOT_RUN:
            query = query.where(latest.c.status.is_(None))
        elif execution_status == "Executed":
            query = query.where(latest.c.status.is_not(None))
        elif execution_status:
            codes = [
                code
                for code, label in EXECUTION_STATUS_BY_RUN_CASE_STATUS.items()
                if label == execution_status
            ]
            query = query.where(latest.c.status.in_(codes))
        if executed_by is not None:
            query = query.where(latest.c.executed_by == executed_by)

    total = (
        db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
        if include_total
        else -1
    )

    if sort_key == "last_executed_at":
        sort_field: Any = latest.c.executed_at  # type: ignore[union-attr]
    elif sort_key == "execution_status":
        labels = dict(EXECUTION_STATUS_BY_RUN_CASE_STATUS)
        sort_field = sql_case(
            *[(latest.c.status == code, label) for code, label in labels.items()],  # type: ignore[union-attr]
            else_=NOT_RUN,
        )
    else:
        sort_field = SORTABLE_FIELDS.get(sort_key, TestCase.created_at)
    descending = sort.startswith("-")
    if sort_key in NULLABLE_SORTS:
        order_clause = (
            sort_field.desc().nulls_last() if descending else sort_field.asc().nulls_last()
        )
    else:
        order_clause = sort_field.desc() if descending else sort_field.asc()
    query = query.order_by(order_clause, TestCase.id)

    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    page = max(page, 1)
    if cursor is None:
        query = query.limit(page_size).offset((page - 1) * page_size)
        return list(db.execute(query).scalars()), total, None

    if sort_field is not TestCase.created_at:
        raise ValidationAppError("Cursor paging requires sort=created_at or sort=-created_at")
    position = pagination.decode_cursor(cursor)
    if position is not None:
        query = query.where(
            pagination.keyset_after(
                TestCase.created_at,
                TestCase.id,
                position,
                created_desc=descending,
                id_desc=False,
            )
        )
    rows = list(db.execute(query.limit(page_size + 1)).scalars())
    next_cursor = None
    if len(rows) > page_size:
        rows = rows[:page_size]
        next_cursor = pagination.encode_cursor(rows[-1].created_at, rows[-1].id)
    return rows, total, next_cursor


def list_test_cases(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    *,
    search: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    assignee_id: UUID | None = None,
    module_id: UUID | None = None,
    quarantined: str | None = None,
    sort: str = "created_at",
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    cursor: str | None = None,
    include_total: bool = True,
    test_type: str | None = None,
    severity: str | None = None,
    automation_status: str | None = None,
    environment: str | None = None,
    execution_status: str | None = None,
    executed_by: UUID | None = None,
) -> tuple[list[TestCase], int, str | None]:
    project = _get_project_or_404(db, tenant_id, project_id)
    _require_project_access(db, project, role_code, user_id)

    query = select(TestCase).where(
        TestCase.tenant_id == tenant_id, TestCase.project_id == project_id
    )
    query = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, query)
    return _filter_sort_page(
        db,
        query,
        tenant_id=tenant_id,
        search=search,
        priority=priority,
        status=status,
        assignee_id=assignee_id,
        module_id=module_id,
        quarantined=quarantined,
        sort=sort,
        page=page,
        page_size=page_size,
        cursor=cursor,
        include_total=include_total,
        test_type=test_type,
        severity=severity,
        automation_status=automation_status,
        environment=environment,
        execution_status=execution_status,
        executed_by=executed_by,
    )


def list_test_cases_all_projects(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    *,
    search: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    assignee_id: UUID | None = None,
    module_id: UUID | None = None,
    quarantined: str | None = None,
    sort: str = "created_at",
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    cursor: str | None = None,
    include_total: bool = True,
    test_type: str | None = None,
    severity: str | None = None,
    automation_status: str | None = None,
    environment: str | None = None,
    execution_status: str | None = None,
    executed_by: UUID | None = None,
) -> tuple[list[TestCase], int, str | None]:
    """One listing across every project the caller may see, with the same
    filters, sorting and paging as the per-project list (the Test Repository
    used to ask each project separately whenever a filter was on).

    Visibility is exactly `_require_project_access`'s rule, expressed as a
    filter instead of a per-project check: Admin and Manager see every project
    in the tenant; anyone else sees only projects they own or are a member of
    -- so a Tester never receives a case from a project they could not open."""
    query = select(TestCase).where(TestCase.tenant_id == tenant_id)
    if role_code not in ("admin", "manager"):
        owned = select(Project.id).where(
            Project.tenant_id == tenant_id, Project.owner_id == user_id
        )
        member_of = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
        query = query.where(or_(TestCase.project_id.in_(owned), TestCase.project_id.in_(member_of)))
    query = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, query)
    return _filter_sort_page(
        db,
        query,
        tenant_id=tenant_id,
        search=search,
        priority=priority,
        status=status,
        assignee_id=assignee_id,
        module_id=module_id,
        quarantined=quarantined,
        sort=sort,
        page=page,
        page_size=page_size,
        cursor=cursor,
        include_total=include_total,
        test_type=test_type,
        severity=severity,
        automation_status=automation_status,
        environment=environment,
        execution_status=execution_status,
        executed_by=executed_by,
    )


def get_test_case(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, test_case_id: UUID
) -> TestCase:
    case = _get_test_case_or_404(db, tenant_id, test_case_id)
    _authorize_case_access(db, tenant_id, role_code, user_id, case)
    return case


def list_linked_requirements(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, test_case_id: UUID
) -> list[dict]:
    """Requirements linked to a case (id + title) -- the case-side view of the
    RTM, so the case detail can show and edit its links without N+1 reads."""
    case = get_test_case(db, tenant_id, role_code, user_id, test_case_id)
    rows = db.execute(
        select(
            Requirement.id,
            Requirement.display_id,
            Requirement.title,
            Requirement.status,
            requirement_links.NEEDS_REVIEW.label("needs_review"),
        )
        .join(RequirementTestCaseLink, RequirementTestCaseLink.requirement_id == Requirement.id)
        .where(
            RequirementTestCaseLink.tenant_id == tenant_id,
            RequirementTestCaseLink.test_case_id == case.id,
        )
        .order_by(Requirement.title)
    ).all()
    return [
        {
            "id": str(r.id),
            "display_id": r.display_id,
            "title": r.title,
            "status": r.status,
            # Null (a link with no version at all) counts as nothing to review.
            "needs_review": bool(r.needs_review),
        }
        for r in rows
    ]


def list_executions(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    test_case_id: UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> TestCaseExecutionListResponse:
    """ADR-116: the execution history of one case for its history tab -- one row
    per test run case (run, date, executor, status, actual result, linked defects,
    version number), newest first. Readable for a soft-deleted case by Admin and
    Manager."""
    case = _get_test_case_or_404(
        db, tenant_id, test_case_id, include_deleted=True, role_code=role_code
    )
    _authorize_case_access(db, tenant_id, role_code, user_id, case)
    set_tenant_context(db, str(tenant_id))

    page = max(page, 1)
    page_size = min(max(page_size, 1), EXECUTION_HISTORY_MAX_PAGE_SIZE)
    when = func.coalesce(TestRunCase.executed_at, TestRunCase.completed_at, TestRunCase.started_at)
    base = (
        select(TestRunCase, TestRun, TestCaseVersion.version_number)
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .join(TestCaseVersion, TestCaseVersion.id == TestRunCase.test_case_version_id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestRunCase.test_case_id == test_case_id,
            TestRun.deleted_at.is_(None),
        )
    )
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = db.execute(
        base.order_by(when.desc().nulls_last(), TestRunCase.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()

    run_case_ids = [rc.id for rc, _run, _v in rows]
    run_ids = [run.id for _rc, run, _v in rows]
    # Executor fallback for legacy run cases that predate executed_by.
    step_executors: dict[UUID, UUID] = {}
    if run_case_ids:
        for rc_id, executor in db.execute(
            select(ExecutionStep.test_run_case_id, ExecutionStep.executed_by)
            .where(
                ExecutionStep.test_run_case_id.in_(run_case_ids),
                ExecutionStep.executed_by.is_not(None),
            )
            .distinct(ExecutionStep.test_run_case_id)
            .order_by(ExecutionStep.test_run_case_id, ExecutionStep.closed_at.desc().nulls_last())
        ):
            step_executors[rc_id] = executor
    names = lookups.value_map(
        db,
        User.id,
        User.name,
        [rc.executed_by for rc, _r, _v in rows] + list(step_executors.values()),
    )
    defects_by_rc: dict[UUID, list[LinkedDefectOut]] = {}
    defects_by_run: dict[UUID, list[LinkedDefectOut]] = {}
    if run_ids:
        for d in db.execute(
            select(
                Defect.id,
                Defect.display_id,
                Defect.title,
                Defect.status,
                Defect.test_run_id,
                Defect.test_run_case_id,
            )
            .where(Defect.test_case_id == test_case_id, Defect.test_run_id.in_(run_ids))
            .order_by(Defect.created_at)
        ):
            out = LinkedDefectOut(id=d.id, display_id=d.display_id, title=d.title, status=d.status)
            if d.test_run_case_id is not None:
                defects_by_rc.setdefault(d.test_run_case_id, []).append(out)
            else:
                defects_by_run.setdefault(d.test_run_id, []).append(out)

    items: list[TestCaseExecutionOut] = []
    for rc, run, version_number in rows:
        executor = rc.executed_by or step_executors.get(rc.id)
        items.append(
            TestCaseExecutionOut(
                test_run_case_id=rc.id,
                test_run_id=run.id,
                run_name=run.name,
                run_type=run.run_type,
                run_finished=run.finished_at is not None,
                executed_at=rc.executed_at or rc.completed_at or rc.started_at,
                executed_by_id=executor,
                executed_by_name=names.get(executor),
                status=rc.status,
                execution_status=execution_status_label(rc.status),
                actual_result=rc.actual_result,
                blocked_reason=rc.blocked_reason,
                version_number=version_number,
                defects=defects_by_rc.get(rc.id, []) + defects_by_run.get(run.id, []),
            )
        )
    return TestCaseExecutionListResponse(items=items, total=total)


def get_field_catalog() -> TestCaseFieldCatalogOut:
    """ADR-116: the 22 fields (keys, labels, types, flags) and the default visible
    columns, so the UI's column picker is driven by the server."""
    fields = [
        FieldSpecOut(
            key=f.key,
            label=f.label,
            type=f.type,
            group=f.group,
            sortable=f.sortable,
            filterable=f.filterable,
            editable=f.editable,
            mandatory_on_create=f.mandatory_on_create,
            default_visible=f.default_visible,
        )
        for f in TEST_CASE_FIELDS
    ]
    return TestCaseFieldCatalogOut(
        fields=fields,
        default_columns=list(DEFAULT_VISIBLE_TEST_CASE_FIELDS),
        sortable=[f.key for f in TEST_CASE_FIELDS if f.sortable],
        filters=[
            "search",
            "priority",
            "status",
            "assignee_id",
            "module_id",
            "test_type",
            "severity",
            "automation_status",
            "environment",
            "execution_status",
            "executed_by",
            "quarantined",
        ],
        automation_statuses=list(AUTOMATION_STATUSES),
        execution_statuses=list(EXECUTION_STATUSES),
    )
