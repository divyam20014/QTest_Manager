"""Quality metrics and defect leakage, with their XLSX exports."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import case, exists, func, select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError
from app.core.field_standards import (
    OPEN_DEFECT_STATUSES,
)
from app.core.ttl_cache import cached_report
from app.core.xlsx_report import SheetSpec, build_workbook
from app.models.defect import Defect, DefectLink
from app.models.execution import ExecutionStep, TestRun
from app.models.project import Project
from app.models.test_asset import Environment, Release
from app.models.test_case import TestCase
from app.schemas.reporting import (
    CycleTimeByProject,
    DefectLeakageReport,
    LeakageAgeBuckets,
    LeakageReleaseRow,
    LeakageTrendPoint,
    QualityMetricsReport,
    RunTypeFilter,
)
from app.services import (
    tester_visibility,
)
from app.services.reporting_service.common import (
    _get_project_or_404,
    _pct,
    accessible_project_ids,
)
from app.services.reporting_service.dashboard import (
    _step_query,
)


@cached_report("quality_metrics")
def get_quality_metrics(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    *,
    days: int = 30,
    project_id: UUID | None = None,
    run_type: RunTypeFilter = "Regression",
) -> QualityMetricsReport:
    """ADR-071: BRD section 2.2 success metrics from real data.

    Definitions (also shown in the UI):
    - Step-level defect precision: of defects raised from a test run
      (`test_run_id` set) and created in the period, the share that point at
      an exact step (`test_case_version_step_id` set, or an `execution_step`
      defect link).
    - Cycle time: mean of `finished_at - created_at` over runs of `run_type`
      created in the period that have finished; unfinished runs are excluded
      rather than counted as zero.
    - Pass rate: share of step verdicts recorded in the period that are
      `pass`, matching the Dashboard's step pass-rate definition.
    - Review-gate coverage: share of all current test cases that are
      `approved` (a snapshot, not period-bound).
    Soft-deleted runs/defects are excluded by the ORM-level filter.
    """
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    since = func.now() - func.make_interval(0, 0, 0, days)

    def scope(query: Any, project_col: Any) -> Any:
        if accessible is not None:
            query = query.where(project_col.in_(accessible))
        if project_id is not None:
            query = query.where(project_col == project_id)
        return query

    # (a) step-level defect precision
    step_linked = (Defect.test_case_version_step_id.is_not(None)) | exists().where(
        DefectLink.defect_id == Defect.id, DefectLink.linkable_type == "execution_step"
    )
    defect_query = scope(
        select(func.count(), func.count().filter(step_linked))
        .select_from(Defect)
        .join(Project, Project.id == Defect.project_id)
        .where(
            Project.tenant_id == tenant_id,
            Defect.test_run_id.is_not(None),
            Defect.created_at >= since,
        ),
        Project.id,
    )
    execution_defects, linked_defects = db.execute(defect_query).one()

    # (b) cycle time of finished runs created in the period
    cycle_seconds = func.extract("epoch", TestRun.finished_at - TestRun.created_at)
    cycle_query = (
        select(Project.id, Project.name, func.count(), func.avg(cycle_seconds))
        .select_from(TestRun)
        .join(Project, Project.id == TestRun.project_id)
        .where(
            Project.tenant_id == tenant_id,
            TestRun.finished_at.is_not(None),
            TestRun.created_at >= since,
        )
    )
    if run_type != "all":
        cycle_query = cycle_query.where(TestRun.run_type == run_type)
    cycle_rows = db.execute(
        scope(cycle_query, Project.id).group_by(Project.id, Project.name).order_by(Project.name)
    ).all()
    by_project = [
        CycleTimeByProject(
            project_id=pid,
            project_name=name,
            finished_run_count=count,
            average_cycle_time_hours=round(float(avg) / 3600, 2) if avg is not None else None,
        )
        for pid, name, count, avg in cycle_rows
    ]
    total_runs = sum(r.finished_run_count for r in by_project)
    weighted = sum((r.average_cycle_time_hours or 0.0) * r.finished_run_count for r in by_project)
    average_cycle = round(weighted / total_runs, 2) if total_runs else None

    # (c) pass rate over verdicts recorded in the period
    step_query = _step_query(
        tenant_id, accessible, project_id, ExecutionStep.verdict, func.count()
    ).where(ExecutionStep.closed_at >= since)
    step_counts: dict[str | None, int] = dict(
        db.execute(step_query.group_by(ExecutionStep.verdict)).tuples().all()
    )
    step_total = sum(step_counts.values())

    # (d) review-gate coverage (current state)
    tc_query = scope(
        select(TestCase.status, func.count())
        .join(Project, Project.id == TestCase.project_id)
        .where(Project.tenant_id == tenant_id),
        Project.id,
    )
    tc_counts: dict[str, int] = dict(db.execute(tc_query.group_by(TestCase.status)).tuples().all())
    tc_total = sum(tc_counts.values())
    approved = tc_counts.get("approved", 0)

    def pct(part: int, whole: int) -> float | None:
        return round(part * 100.0 / whole, 1) if whole else None

    return QualityMetricsReport(
        period_days=days,
        project_id=project_id,
        run_type=run_type,
        execution_defect_count=execution_defects,
        step_linked_defect_count=linked_defects,
        step_defect_precision_percentage=pct(linked_defects, execution_defects),
        finished_run_count=total_runs,
        average_cycle_time_hours=average_cycle,
        cycle_time_by_project=by_project,
        step_sample_size=step_total,
        step_pass_percentage=pct(step_counts.get("pass", 0), step_total),
        total_test_cases=tc_total,
        approved_test_cases=approved,
        review_gate_coverage_percentage=pct(approved, tc_total),
    )


def _quality_metrics_rows(report: QualityMetricsReport) -> list[tuple[str, Any]]:
    def val(v: Any) -> Any:
        return "No data in this period" if v is None else v

    return [
        ("Period (days)", report.period_days),
        ("Run type for cycle time", report.run_type),
        ("Step-level defect precision (%)", val(report.step_defect_precision_percentage)),
        ("  Execution-raised defects", report.execution_defect_count),
        ("  ...of which linked to a step", report.step_linked_defect_count),
        ("Average cycle time (hours)", val(report.average_cycle_time_hours)),
        ("  Finished runs counted", report.finished_run_count),
        ("Step pass rate (%)", val(report.step_pass_percentage)),
        ("  Step verdicts counted", report.step_sample_size),
        ("Review-gate coverage (% Approved)", val(report.review_gate_coverage_percentage)),
        ("  Approved test cases", report.approved_test_cases),
        ("  Total test cases", report.total_test_cases),
    ]


def quality_metrics_sheets(report: QualityMetricsReport) -> list[SheetSpec]:
    return [
        SheetSpec(
            "Quality Metrics",
            ["Metric", "Value"],
            _quality_metrics_rows(report),
            title="Q-Vera Quality Metrics",
        ),
        SheetSpec(
            "Cycle Time by Project",
            ["Project", "Finished Runs", "Average Cycle Time (hours)"],
            [
                (r.project_name, r.finished_run_count, r.average_cycle_time_hours)
                for r in report.cycle_time_by_project
            ],
        ),
    ]


def quality_metrics_to_xlsx(report: QualityMetricsReport) -> bytes:
    return build_workbook(quality_metrics_sheets(report))


PRODUCTION_ENV_NAMES = ("production", "prod")


@cached_report("defect_leakage")
def get_defect_leakage(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> DefectLeakageReport:
    """ADR-097. A defect has 'escaped' when it is linked (fixed_in_release_id) to a
    release that has shipped (release_date set and not in the future), OR its
    environment (Environment.name, else the legacy free-text column) is 'production'
    or 'prod' (case-insensitive). Releases have no status column, so the date is the
    only 'released' signal."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if project_id is not None:
        if accessible is not None and project_id not in accessible:
            raise ForbiddenError("Project not accessible")
        _get_project_or_404(db, tenant_id, project_id)

    # ADR-113: grouped in SQL (month / age bucket / release / environment are the
    # only things the report derives from a defect row), so a 100k-defect tenant
    # sends back a few hundred rows instead of every defect.
    age = func.now() - Defect.created_at
    age_bucket = case(
        (age < func.make_interval(0, 0, 0, 7), 0),
        (age < func.make_interval(0, 0, 0, 31), 1),
        else_=2,
    )
    month_expr = func.to_char(Defect.created_at, "YYYY-MM")
    query = (
        select(
            Defect.severity,
            Defect.status,
            month_expr,
            age_bucket,
            Defect.fixed_in_release_id,
            Environment.name,
            Defect.environment,
            func.count(),
        )
        .select_from(Defect)
        .outerjoin(Environment, Environment.id == Defect.environment_id)
        .where(Defect.tenant_id == tenant_id)
    )
    if project_id is not None:
        query = query.where(Defect.project_id == project_id)
    elif accessible is not None:
        query = query.where(Defect.project_id.in_(accessible))
    if date_from is not None:
        start = datetime(date_from.year, date_from.month, date_from.day, tzinfo=UTC)
        query = query.where(Defect.created_at >= start)
    if date_to is not None:
        end = datetime(date_to.year, date_to.month, date_to.day, tzinfo=UTC) + timedelta(days=1)
        query = query.where(Defect.created_at < end)
    rows = db.execute(
        query.group_by(
            Defect.severity,
            Defect.status,
            month_expr,
            age_bucket,
            Defect.fixed_in_release_id,
            Environment.name,
            Defect.environment,
        )
    ).all()

    today = datetime.now(UTC).date()
    rel_query = select(Release.id, Release.name, Release.release_date, Release.project_id).where(
        Release.tenant_id == tenant_id
    )
    if project_id is not None:
        rel_query = rel_query.where(Release.project_id == project_id)
    releases = {r.id: r for r in db.execute(rel_query).all()}

    overall_sev: dict[str, int] = {}
    buckets = LeakageAgeBuckets()
    per_release: dict[UUID | None, dict[str, Any]] = {}
    trend: dict[str, list[int]] = {}
    total = escaped = open_escaped = 0

    for severity, status, month_key, bucket, release_id, env_name, env_text, n in rows:
        rel = releases.get(release_id) if release_id is not None else None
        released = rel is not None and rel.release_date is not None and rel.release_date <= today
        env = (env_name or env_text or "").strip().lower()
        is_escaped = released or env in PRODUCTION_ENV_NAMES
        slot = per_release.setdefault(
            release_id if rel is not None else None,
            {"total": 0, "escaped": 0, "open": 0, "sev": {}},
        )
        month = trend.setdefault(month_key, [0, 0])
        total += n
        slot["total"] += n
        month[0] += n
        if not is_escaped:
            continue
        escaped += n
        slot["escaped"] += n
        month[1] += n
        overall_sev[severity] = overall_sev.get(severity, 0) + n
        slot["sev"][severity] = slot["sev"].get(severity, 0) + n
        if status in OPEN_DEFECT_STATUSES:
            open_escaped += n
            slot["open"] += n
            if bucket == 0:
                buckets.under_7d += n
            elif bucket == 1:
                buckets.d7_to_30 += n
            else:
                buckets.over_30d += n

    release_rows = []
    for rid, slot in per_release.items():
        rel = releases.get(rid) if rid is not None else None
        release_rows.append(
            LeakageReleaseRow(
                release_id=rid,
                release_name=rel.name if rel is not None else "No release",
                project_id=rel.project_id if rel is not None else None,
                release_date=rel.release_date.isoformat() if rel and rel.release_date else None,
                total_defects=slot["total"],
                escaped_defects=slot["escaped"],
                leakage_percentage=_pct(slot["escaped"], slot["total"]),
                detection_effectiveness_percentage=_pct(
                    slot["total"] - slot["escaped"], slot["total"]
                ),
                open_escaped_defects=slot["open"],
                escaped_by_severity=slot["sev"],
            )
        )
    release_rows.sort(key=lambda r: (r.release_id is None, r.release_date or "", r.release_name))

    case_q = (
        select(func.count())
        .select_from(TestCase)
        .where(TestCase.tenant_id == tenant_id, TestCase.quarantined.is_(True))
    )
    if project_id is not None:
        case_q = case_q.where(TestCase.project_id == project_id)
    elif accessible is not None:
        case_q = case_q.where(TestCase.project_id.in_(accessible))
    case_q = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, case_q)
    quarantined_cases = db.execute(case_q).scalar_one()

    return DefectLeakageReport(
        project_id=project_id,
        date_from=date_from.isoformat() if date_from else None,
        date_to=date_to.isoformat() if date_to else None,
        total_defects=total,
        escaped_defects=escaped,
        leakage_percentage=_pct(escaped, total),
        detection_effectiveness_percentage=_pct(total - escaped, total),
        open_escaped_defects=open_escaped,
        open_escaped_age_buckets=buckets,
        escaped_by_severity=overall_sev,
        quarantined_test_cases=quarantined_cases,
        releases=release_rows,
        trend=[
            LeakageTrendPoint(
                period=p,
                total_defects=v[0],
                escaped_defects=v[1],
                leakage_percentage=_pct(v[1], v[0]),
            )
            for p, v in sorted(trend.items())
        ],
    )


def defect_leakage_to_xlsx(report: DefectLeakageReport) -> bytes:
    def val(v: Any) -> Any:
        return "No defects" if v is None else v

    summary = [
        ("Total defects", report.total_defects),
        ("Escaped defects", report.escaped_defects),
        ("Leakage (%)", val(report.leakage_percentage)),
        ("Detection effectiveness (%)", val(report.detection_effectiveness_percentage)),
        ("Open escaped defects", report.open_escaped_defects),
        ("  Open escaped < 7 days", report.open_escaped_age_buckets.under_7d),
        ("  Open escaped 7-30 days", report.open_escaped_age_buckets.d7_to_30),
        ("  Open escaped > 30 days", report.open_escaped_age_buckets.over_30d),
        ("Quarantined test cases (not counted as passing)", report.quarantined_test_cases),
    ]
    by_release = [
        (
            r.release_name,
            r.release_date or "",
            r.total_defects,
            r.escaped_defects,
            val(r.leakage_percentage),
            val(r.detection_effectiveness_percentage),
            r.open_escaped_defects,
        )
        for r in report.releases
    ]
    return build_workbook(
        [
            SheetSpec(
                "Defect Leakage", ["Metric", "Value"], summary, title="Q-Vera Defect Leakage"
            ),
            SheetSpec(
                "By Release",
                [
                    "Release",
                    "Release date",
                    "Total",
                    "Escaped",
                    "Leakage (%)",
                    "Detection effectiveness (%)",
                    "Open escaped",
                ],
                by_release,
            ),
        ]
    )
