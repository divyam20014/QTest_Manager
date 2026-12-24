"""Defect listing, filtering, sorting, counts and the field catalogue."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core import pagination
from app.core.errors import ValidationAppError
from app.core.field_standards import (
    ALLOWED_TRANSITIONS,
    DEFAULT_VISIBLE_DEFECT_FIELDS,
    DEFECT_FIELDS,
    DEFECT_STATUSES,
    RESOLUTIONS,
)
from app.models.defect import Defect, DefectLink
from app.models.execution import ExecutionStep, TestRunCase
from app.models.identity import User
from app.schemas.defect import (
    DefectFieldCatalogOut,
    DefectFieldSpecOut,
)
from app.services import (
    task_service,
)
from app.services.defect_service.access import (
    _assigned_project_ids,
    _get_project_or_404,
    _require_project_access,
)
from app.services.defect_service.workflow import next_statuses

# --- listing ----------------------------------------------------------------------------


def _escape_like(value: str) -> str:
    return value.replace("/", "//").replace("%", "/%").replace("_", "/_")


DEFECT_MAX_PAGE_SIZE = 100
# Hard ceiling for the legacy un-paged list (`GET /defects` without `page_size`),
# which used to return every matching defect (100k rows = a 50 s, 6.7 MB response
# on a large tenant). Callers that need more must page (ADR-113).
DEFECT_PLAIN_LIST_CAP = 1000

# Sorts of the list (`sort=field` ascending, `sort=-field` descending). Severity,
# priority and status sort by rank (most severe / highest / furthest along = largest).
SORT_FIELDS = (
    "display_id",
    "title",
    "severity",
    "priority",
    "status",
    "assignee",
    "date_reported",
    "created_at",
    "fix_version",
)
DEFAULT_SORT = "-created_at"
_SEVERITY_RANK = {"Critical": 5, "Major": 4, "High": 4, "Medium": 3, "Minor": 2, "Low": 1}
_PRIORITY_RANK = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}
_STATUS_RANK = {s: i for i, s in enumerate(DEFECT_STATUSES)}


@dataclass
class DefectFilters:
    """Everything the list, the status counts and the export can narrow by."""

    project_id: UUID | None = None
    statuses: list[str] = field(default_factory=list)
    severities: list[str] = field(default_factory=list)
    priorities: list[str] = field(default_factory=list)
    assignee_id: UUID | None = None
    reported_by: UUID | None = None
    module_id: UUID | None = None
    labels: list[str] = field(default_factory=list)
    test_case_id: UUID | None = None
    task_id: UUID | None = None
    include_sub_tasks: bool = False
    test_run_id: UUID | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    fix_version: str | None = None
    environment: str | None = None
    resolution: str | None = None
    search: str | None = None
    ids: list[UUID] | None = None


def split_values(raw: Iterable[str] | None) -> list[str]:
    """Repeated and comma-separated query values -> one clean list."""
    out: list[str] = []
    for item in raw or []:
        for part in item.split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


def _defects_query(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    f: DefectFilters,
    *,
    with_status: bool = True,
) -> Select[tuple[Defect]]:
    query = select(Defect).where(Defect.tenant_id == tenant_id)

    if f.project_id is not None:
        project = _get_project_or_404(db, tenant_id, f.project_id)
        _require_project_access(db, project, role_code, user_id)
        query = query.where(Defect.project_id == f.project_id)
    elif role_code == "tester":
        query = query.where(Defect.project_id.in_(_assigned_project_ids(db, user_id)))

    if f.test_case_id is not None:
        # Reverse navigation (test case -> its defects): the primary FK or a link row.
        linked = select(DefectLink.defect_id).where(
            DefectLink.linkable_type == "test_case", DefectLink.linkable_id == f.test_case_id
        )
        query = query.where(or_(Defect.test_case_id == f.test_case_id, Defect.id.in_(linked)))

    if with_status and f.statuses:
        query = query.where(Defect.status.in_(f.statuses))
    if f.severities:
        query = query.where(Defect.severity.in_(f.severities))
    if f.priorities:
        query = query.where(Defect.priority.in_(f.priorities))
    if f.assignee_id is not None:
        query = query.where(Defect.assigned_to == f.assignee_id)
    if f.module_id is not None:
        query = query.where(Defect.module_id == f.module_id)
    if f.task_id is not None:
        task_ids = (
            task_service.subtree_task_ids(db, tenant_id, f.task_id)
            if f.include_sub_tasks
            else [f.task_id]
        )
        query = query.where(Defect.task_id.in_(task_ids))
    if f.labels:
        query = query.where(Defect.labels.contains([label.lower() for label in f.labels]))
    if f.fix_version:
        query = query.where(func.lower(Defect.fix_version) == f.fix_version.strip().lower())
    if f.environment:
        query = query.where(
            Defect.environment.ilike(f"%{_escape_like(f.environment.strip())}%", escape="/")
        )
    if f.resolution:
        query = query.where(Defect.resolution == f.resolution)
    if f.ids is not None:
        query = query.where(Defect.id.in_(f.ids))
    if f.search and f.search.strip():
        term = f.search.strip()
        pattern = f"%{_escape_like(term)}%"
        # ILIKE with an escaped needle (not `icontains`, which renders lower(title) LIKE)
        # so the pg_trgm GIN indexes on display_id / title / description can serve it
        # (ADR-113, ADR-118); a label matches exactly.
        query = query.where(
            or_(
                Defect.display_id.ilike(pattern, escape="/"),
                Defect.title.ilike(pattern, escape="/"),
                Defect.description.ilike(pattern, escape="/"),
                Defect.labels.contains([term.lower()]),
            )
        )
    if f.reported_by is not None:
        query = query.where(Defect.reported_by == f.reported_by)
    if f.created_from is not None:
        query = query.where(Defect.created_at >= f.created_from)
    if f.created_to is not None:
        query = query.where(Defect.created_at <= f.created_to)
    if f.test_run_id is not None:
        # GAP-20: lets a client (e.g. the Execution Console) ask "which
        # steps in this specific run already have a defect reported?" in
        # one batched call, scoped to this run so defects from other runs
        # against the same step definition (test_case_version_step_id,
        # which persists across reruns) don't false-positive. Also matches
        # defects *linked* (not originally created from) a step in this
        # run, so "link to existing defect" shows up as reported too.
        run_step_ids = select(ExecutionStep.id).where(
            ExecutionStep.test_run_case_id.in_(
                select(TestRunCase.id).where(TestRunCase.test_run_id == f.test_run_id)
            )
        )
        run_case_ids = select(TestRunCase.id).where(TestRunCase.test_run_id == f.test_run_id)
        linked_defect_ids = select(DefectLink.defect_id).where(
            or_(
                and_(
                    DefectLink.linkable_type == "execution_step",
                    DefectLink.linkable_id.in_(run_step_ids),
                ),
                # ADR-118: a defect linked to a run case (not to one of its steps).
                and_(
                    DefectLink.linkable_type == "test_run_case",
                    DefectLink.linkable_id.in_(run_case_ids),
                ),
            )
        )
        query = query.where(
            or_(Defect.test_run_id == f.test_run_id, Defect.id.in_(linked_defect_ids))
        )

    return query


def parse_sort(sort: str | None) -> tuple[str, bool]:
    """`field` / `-field` -> (field, descending); an unknown field is a 422."""
    raw = (sort or DEFAULT_SORT).strip()
    descending = raw.startswith("-")
    name = raw[1:] if descending else raw
    if name not in SORT_FIELDS:
        raise ValidationAppError(
            f"Unknown sort '{raw}'. Valid sorts: {', '.join(SORT_FIELDS)} (prefix - to reverse).",
            fields={"sort": f"Unknown sort '{raw}'"},
        )
    return name, descending


def _rank(column: Any, ranks: dict[str, int]) -> Any:
    return case(*[(column == k, v) for k, v in ranks.items()], else_=0)


def _apply_sort(query: Select, sort: str | None) -> Select:
    name, desc = parse_sort(sort)
    expr: Any
    if name == "display_id":
        expr = Defect.display_seq
    elif name in ("date_reported", "created_at"):
        expr = Defect.created_at
    elif name == "title":
        expr = func.lower(Defect.title)
    elif name == "severity":
        expr = _rank(Defect.severity, _SEVERITY_RANK)
    elif name == "priority":
        expr = _rank(Defect.priority, _PRIORITY_RANK)
    elif name == "status":
        expr = _rank(Defect.status, _STATUS_RANK)
    elif name == "fix_version":
        expr = func.lower(Defect.fix_version)
    else:  # assignee
        query = query.outerjoin(User, User.id == Defect.assigned_to)
        expr = func.lower(User.name)
    ordering = expr.desc().nulls_last() if desc else expr.asc().nulls_last()
    return query.order_by(ordering, Defect.id)


def list_defects(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    f: DefectFilters,
    sort: str | None = None,
) -> list[Defect]:
    query = _defects_query(db, tenant_id, role_code, user_id, f)
    return list(db.execute(_apply_sort(query, sort).limit(DEFECT_PLAIN_LIST_CAP)).scalars())


def list_defects_page(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    f: DefectFilters,
    page: int,
    page_size: int,
    sort: str | None = None,
    cursor: str | None = None,
    include_total: bool = True,
) -> tuple[list[Defect], int, str | None]:
    """ADR-078: one page of the same listing plus how many match in all. Same visibility
    and filters as `list_defects` (they share `_defects_query`). `cursor` (ADR-113)
    switches to keyset paging over (created_at DESC, id) -- newest-first sort only -- and
    `include_total=False` skips the COUNT (total = -1); the third return value is the
    next page's cursor (None on the last page / in offset mode)."""
    query = _defects_query(db, tenant_id, role_code, user_id, f)
    total = (
        db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
        if include_total
        else -1
    )
    page_size = min(max(page_size, 1), DEFECT_MAX_PAGE_SIZE)
    page = max(page, 1)
    if cursor is None:
        ordered = _apply_sort(query, sort)
        rows = db.execute(ordered.limit(page_size).offset((page - 1) * page_size)).scalars()
        return list(rows), total, None
    if (sort or DEFAULT_SORT) != DEFAULT_SORT:
        raise ValidationAppError(
            "Cursor paging is only available for the default newest-first order",
            fields={"cursor": "Not available with this sort"},
        )
    ordered = query.order_by(Defect.created_at.desc(), Defect.id)
    position = pagination.decode_cursor(cursor)
    if position is not None:
        ordered = ordered.where(
            pagination.keyset_after(
                Defect.created_at, Defect.id, position, created_desc=True, id_desc=False
            )
        )
    found = list(db.execute(ordered.limit(page_size + 1)).scalars())
    next_cursor = None
    if len(found) > page_size:
        found = found[:page_size]
        next_cursor = pagination.encode_cursor(found[-1].created_at, found[-1].id)
    return found, total, next_cursor


def defect_status_counts(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, f: DefectFilters
) -> dict[str, int]:
    """ADR-078: matching defects per status, under every filter EXCEPT status, so the
    Defects page's status tabs can show each tab's count while only one page of rows
    is loaded."""
    query = _defects_query(db, tenant_id, role_code, user_id, f, with_status=False)
    sub = query.subquery()
    rows = db.execute(select(sub.c.status, func.count()).group_by(sub.c.status)).all()
    return {status: count for status, count in rows}


def get_field_catalog() -> DefectFieldCatalogOut:
    """ADR-118: the 22 fields (keys, labels, types, flags) and the default visible
    columns, so the UI's column picker and the export are driven by the server."""
    from app.services import defect_export_service

    return DefectFieldCatalogOut(
        fields=[
            DefectFieldSpecOut(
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
            for f in DEFECT_FIELDS
        ],
        default_columns=list(DEFAULT_VISIBLE_DEFECT_FIELDS),
        sortable=list(SORT_FIELDS),
        filters=[
            "project_id",
            "status",
            "severity",
            "priority",
            "assignee_id",
            "reported_by",
            "module_id",
            "labels",
            "test_case_id",
            "created_from",
            "created_to",
            "fix_version",
            "environment",
            "resolution",
            "search",
        ],
        statuses=list(DEFECT_STATUSES),
        resolutions=list(RESOLUTIONS),
        transitions={k: next_statuses(k) for k in ALLOWED_TRANSITIONS},
        export_columns=list(defect_export_service.EXPORT_COLUMN_KEYS),
    )
