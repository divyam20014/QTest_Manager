"""The aggregate report builder, execution and defect trends, defect ageing and reopen counts."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, null, select
from sqlalchemy.orm import Session

from app.core.field_standards import (
    CLOSED_DEFECT_STATUSES,
    PARKED_DEFECT_STATUSES,
)
from app.core.ttl_cache import cached_report
from app.core.xlsx_report import SheetSpec, build_workbook
from app.models.defect import Defect
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.project import Project
from app.models.test_case import TestCase
from app.schemas.project import NO_DOMAIN
from app.schemas.reporting import (
    AggregateReport,
    AggregateRow,
    DefectAgingSeverityBucket,
    DefectAgingSummary,
    DefectTrendPoint,
    DefectTrendReport,
    ExecutionTrendPoint,
    ExecutionTrendReport,
    GroupBy,
    Metric,
    MostReopenedDefect,
    ReopenSummary,
)
from app.services import (
    tester_visibility,
)
from app.services.defect_service import SLA_DAYS_ALL, SLA_DAYS_BY_SEVERITY
from app.services.reporting_service.common import (
    DEFAULT_SLA_DAYS,
    _resolve_user_names,
    accessible_project_ids,
)
from app.services.reporting_service.dashboard import (
    _step_query,
)


@cached_report("aggregate")
def get_aggregate_report(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    metric: Metric,
    group_by: GroupBy,
    *,
    project_id: UUID | None = None,
    domain: str | None = None,
    assignee_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    priority: str | None = None,
    status: str | None = None,
) -> AggregateReport:
    """Report filters (ADR-038): project/domain/assignee/date-range narrow
    the result set for any metric; priority/status specifically narrow by
    the *test case's own* priority/authoring-status, joined in for every
    metric (not just the "priority"/"test_case_status" metrics themselves)
    -- e.g. "show defect severity breakdown, but only for Critical-priority
    test cases." Defects with no linked test case (standalone) are excluded
    whenever a priority/status filter is applied, which is correct: there
    is nothing for such a filter to match against.
    """
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    # ADR-113: the test case is only joined in when a priority/status filter needs
    # its columns (every run case has a case, and a defect's case link is optional,
    # so skipping the join changes no row counts). It was a 500k-row join per call.
    needs_case = priority is not None or status is not None
    tc_priority_col: Any = TestCase.priority if needs_case else null()
    tc_status_col: Any = TestCase.status if needs_case else null()

    base: Any
    if metric == "run_status":
        base = (
            select(
                TestRunCase.status.label("value"),
                TestRunCase.assigned_to.label("assignee_id"),
                Project.id.label("project_id"),
                Project.name.label("project_name"),
                func.coalesce(Project.domain, NO_DOMAIN).label("domain"),
                tc_priority_col.label("tc_priority"),
                tc_status_col.label("tc_status"),
                TestRun.created_at.label("created_at"),
            )
            .join(TestRun, TestRun.id == TestRunCase.test_run_id)
            .join(Project, Project.id == TestRun.project_id)
            .where(Project.tenant_id == tenant_id)
        )
        if needs_case:
            base = base.join(TestCase, TestCase.id == TestRunCase.test_case_id)
    elif metric in ("priority", "test_case_status"):
        value_col: Any = TestCase.priority if metric == "priority" else TestCase.status
        base = (
            select(
                value_col.label("value"),
                TestCase.assignee_id.label("assignee_id"),
                Project.id.label("project_id"),
                Project.name.label("project_name"),
                func.coalesce(Project.domain, NO_DOMAIN).label("domain"),
                TestCase.priority.label("tc_priority"),
                TestCase.status.label("tc_status"),
                TestCase.created_at.label("created_at"),
            )
            .join(Project, Project.id == TestCase.project_id)
            .where(Project.tenant_id == tenant_id)
        )
        base = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, base)
    elif metric in ("defect_severity", "defect_status", "defect_root_cause"):
        if metric == "defect_severity":
            value_col = Defect.severity
        elif metric == "defect_status":
            value_col = Defect.status
        else:
            # Uncategorized defects group together rather than vanishing
            # from the report (root_cause is nullable -- set at any point
            # during triage, not required at creation).
            value_col = func.coalesce(Defect.root_cause, "uncategorized")
        base = (
            select(
                value_col.label("value"),
                Defect.assigned_to.label("assignee_id"),
                Project.id.label("project_id"),
                Project.name.label("project_name"),
                func.coalesce(Project.domain, NO_DOMAIN).label("domain"),
                tc_priority_col.label("tc_priority"),
                tc_status_col.label("tc_status"),
                Defect.created_at.label("created_at"),
            )
            .join(Project, Project.id == Defect.project_id)
            .where(Project.tenant_id == tenant_id)
        )
        if needs_case:
            base = base.outerjoin(TestCase, TestCase.id == Defect.test_case_id)
    else:
        raise ValueError(f"Unknown metric: {metric}")  # schema already restricts this

    if accessible is not None:
        base = base.where(Project.id.in_(accessible))
    if project_id is not None:
        base = base.where(Project.id == project_id)
    if domain == NO_DOMAIN:
        base = base.where(Project.domain.is_(None))
    elif domain is not None:
        base = base.where(Project.domain == domain)

    subq = base.subquery()

    filtered = select(subq)
    if assignee_id is not None:
        filtered = filtered.where(subq.c.assignee_id == assignee_id)
    if date_from is not None:
        filtered = filtered.where(subq.c.created_at >= date_from)
    if date_to is not None:
        filtered = filtered.where(subq.c.created_at <= date_to)
    if priority is not None:
        filtered = filtered.where(subq.c.tc_priority == priority)
    if status is not None:
        filtered = filtered.where(subq.c.tc_status == status)
    filtered_subq = filtered.subquery()

    group_cols: list[Any]
    if group_by == "project":
        group_cols = [
            filtered_subq.c.project_id,
            filtered_subq.c.project_name,
            filtered_subq.c.value,
        ]
    elif group_by == "domain":
        group_cols = [filtered_subq.c.domain, filtered_subq.c.value]
    elif group_by == "assignee":
        group_cols = [filtered_subq.c.assignee_id, filtered_subq.c.value]
    else:
        raise ValueError(f"Unknown group_by: {group_by}")

    rows = db.execute(select(*group_cols, func.count()).group_by(*group_cols)).all()

    if group_by == "assignee":
        assignee_ids = {r[0] for r in rows if r[0] is not None}
        names = _resolve_user_names(db, assignee_ids)

    result_rows: list[AggregateRow] = []
    for row in rows:
        *group_values, value, count = row
        if group_by == "project":
            row_project_id, project_name = group_values
            result_rows.append(
                AggregateRow(
                    group_key=str(row_project_id),
                    group_label=project_name,
                    value=value,
                    count=count,
                )
            )
        elif group_by == "domain":
            (row_domain,) = group_values
            result_rows.append(
                AggregateRow(group_key=None, group_label=row_domain, value=value, count=count)
            )
        else:
            (row_assignee_id,) = group_values
            label = (
                names.get(row_assignee_id, "Unassigned")
                if row_assignee_id is not None
                else "Unassigned"
            )
            result_rows.append(
                AggregateRow(
                    group_key=str(row_assignee_id) if row_assignee_id is not None else None,
                    group_label=label,
                    value=value,
                    count=count,
                )
            )

    return AggregateReport(metric=metric, group_by=group_by, rows=result_rows)


@cached_report("execution_trend")
def get_execution_trend(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    days: int = 30,
    project_id: UUID | None = None,
) -> ExecutionTrendReport:
    """Daily pass/fail/ignore verdict counts over the trailing `days` days
    (spec D's "Execution Trends" metric) -- a time-bucketed series, distinct
    from the current-state snapshot the other metrics compute."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    query = _step_query(
        tenant_id,
        accessible,
        project_id,
        func.date(ExecutionStep.closed_at).label("day"),
        ExecutionStep.verdict,
        func.count(),
    ).where(ExecutionStep.closed_at >= func.now() - func.make_interval(0, 0, 0, days))

    rows = db.execute(query.group_by("day", ExecutionStep.verdict).order_by("day")).all()

    by_day: dict[str, dict[str, int]] = {}
    for day, verdict, count in rows:
        key = day.isoformat()
        by_day.setdefault(key, {"pass": 0, "fail": 0, "ignore": 0})
        by_day[key][verdict] = count

    points = [
        ExecutionTrendPoint(
            date=day,
            pass_count=counts["pass"],
            fail_count=counts["fail"],
            ignore_count=counts["ignore"],
        )
        for day, counts in sorted(by_day.items())
    ]
    return ExecutionTrendReport(points=points)


@cached_report("defect_trend")
def get_defect_trend(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    days: int = 30,
    project_id: UUID | None = None,
) -> DefectTrendReport:
    """Daily opened-vs-closed defect counts over the trailing `days` days
    (PV-6.5) -- distinct from get_domain_distribution's current-snapshot
    open-count, this is a time series of the defect *flow*, mirroring
    get_execution_trend's shape for the analogous metric."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    opened_query = (
        select(func.date(Defect.created_at).label("day"), func.count())
        .select_from(Defect)
        .join(Project, Project.id == Defect.project_id)
        .where(
            Project.tenant_id == tenant_id,
            Defect.created_at >= func.now() - func.make_interval(0, 0, 0, days),
        )
    )
    closed_query = (
        select(func.date(Defect.closed_at).label("day"), func.count())
        .select_from(Defect)
        .join(Project, Project.id == Defect.project_id)
        .where(
            Project.tenant_id == tenant_id,
            Defect.closed_at.is_not(None),
            Defect.closed_at >= func.now() - func.make_interval(0, 0, 0, days),
        )
    )
    if accessible is not None:
        opened_query = opened_query.where(Project.id.in_(accessible))
        closed_query = closed_query.where(Project.id.in_(accessible))
    if project_id is not None:
        opened_query = opened_query.where(Project.id == project_id)
        closed_query = closed_query.where(Project.id == project_id)

    by_day: dict[str, dict[str, int]] = {}
    for day, count in db.execute(opened_query.group_by("day")).all():
        by_day.setdefault(day.isoformat(), {"opened": 0, "closed": 0})["opened"] = count
    for day, count in db.execute(closed_query.group_by("day")).all():
        by_day.setdefault(day.isoformat(), {"opened": 0, "closed": 0})["closed"] = count

    points = [
        DefectTrendPoint(date=day, opened_count=counts["opened"], closed_count=counts["closed"])
        for day, counts in sorted(by_day.items())
    ]
    return DefectTrendReport(points=points)


@cached_report("defect_aging")
def get_defect_aging_summary(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID | None = None,
) -> DefectAgingSummary:
    """Currently-open defects bucketed by severity, each flagged against
    its severity's SLA budget (PV-6.2) via the same compute_aging used on
    every DefectOut -- this just aggregates it instead of showing it
    per-defect."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    # ADR-113: aggregated in SQL (one row per severity) instead of loading every
    # open defect. Same rule as `compute_aging` for an open defect: breached when
    # age_days = floor(now - created_at in days) exceeds the severity's SLA budget,
    # i.e. when the age is at least (budget + 1) whole days.
    sla_days = case(
        *[(Defect.severity == sev, days) for sev, days in SLA_DAYS_ALL.items()],
        else_=DEFAULT_SLA_DAYS,
    )
    breached_expr = and_(
        Defect.status.notin_(PARKED_DEFECT_STATUSES),
        (func.now() - Defect.created_at) >= func.make_interval(0, 0, 0, sla_days + 1),
    )
    query = (
        select(Defect.severity, func.count(), func.count().filter(breached_expr))
        .select_from(Defect)
        .join(Project, Project.id == Defect.project_id)
        .where(Project.tenant_id == tenant_id, Defect.status.notin_(CLOSED_DEFECT_STATUSES))
    )
    if accessible is not None:
        query = query.where(Project.id.in_(accessible))
    if project_id is not None:
        query = query.where(Project.id == project_id)

    counts: dict[str, dict[str, int]] = {
        sev: {"open": 0, "breached": 0} for sev in SLA_DAYS_BY_SEVERITY
    }
    for severity, open_count, breached_count in db.execute(query.group_by(Defect.severity)).all():
        bucket = counts.setdefault(severity, {"open": 0, "breached": 0})
        bucket["open"] += open_count
        bucket["breached"] += breached_count

    buckets = [
        DefectAgingSeverityBucket(severity=sev, open_count=c["open"], breached_count=c["breached"])
        for sev, c in counts.items()
    ]
    return DefectAgingSummary(
        buckets=buckets,
        total_open=sum(c["open"] for c in counts.values()),
        total_breached=sum(c["breached"] for c in counts.values()),
    )


@cached_report("reopen_summary")
def get_reopen_summary(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID | None = None,
    top_n: int = 10,
) -> ReopenSummary:
    """PV-6.3 reopen-rate analytics -- counts defect_service.reopen_defect
    events, which are the only writer of reopened_count/last_reopened_at."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    def scoped(q: Any) -> Any:
        q = q.join(Project, Project.id == Defect.project_id).where(Project.tenant_id == tenant_id)
        if accessible is not None:
            q = q.where(Project.id.in_(accessible))
        if project_id is not None:
            q = q.where(Project.id == project_id)
        return q

    # ADR-113: totals in SQL; only the top-N reopened defects are fetched.
    total_defects, reopened_count, reopen_events = db.execute(
        scoped(
            select(
                func.count(),
                func.count().filter(Defect.reopened_count > 0),
                func.coalesce(func.sum(Defect.reopened_count), 0),
            ).select_from(Defect)
        )
    ).one()
    most_reopened = list(
        db.execute(
            scoped(select(Defect).where(Defect.reopened_count > 0))
            .order_by(Defect.reopened_count.desc(), Defect.id)
            .limit(top_n)
        ).scalars()
    )

    return ReopenSummary(
        total_defects=total_defects,
        reopened_defects=reopened_count,
        reopen_rate=(reopened_count / total_defects) if total_defects else 0.0,
        total_reopen_events=int(reopen_events),
        most_reopened=[
            MostReopenedDefect(
                defect_id=d.id,
                title=d.title,
                status=d.status,
                reopened_count=d.reopened_count,
                last_reopened_at=d.last_reopened_at,
            )
            for d in most_reopened
            if d.last_reopened_at is not None
        ],
    )


def aggregate_report_to_xlsx(report: AggregateReport, filters: dict[str, str]) -> bytes:
    values = sorted({r.value for r in report.rows})
    labels: list[str] = []
    matrix: dict[str, dict[str, int]] = {}
    for r in report.rows:
        if r.group_label not in matrix:
            labels.append(r.group_label)
            matrix[r.group_label] = {}
        matrix[r.group_label][r.value] = matrix[r.group_label].get(r.value, 0) + r.count
    pivot_rows = [
        (label, *(matrix[label].get(v, 0) for v in values), sum(matrix[label].values()))
        for label in labels
    ]
    return build_workbook(
        [
            SheetSpec(
                "Report",
                [f"Group ({report.group_by})", *values, "Total"],
                pivot_rows,
                title=f"Q-Vera report: {report.metric} by {report.group_by}",
                notes=[(k, v) for k, v in filters.items() if v],
            ),
            SheetSpec(
                "Data",
                ["Group", "Value", "Count"],
                [(r.group_label, r.value, r.count) for r in report.rows],
            ),
        ]
    )
