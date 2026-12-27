"""Release readiness, workload, flaky tests and upcoming milestones."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError
from app.core.field_standards import (
    OPEN_DEFECT_STATUSES,
)
from app.core.ttl_cache import cached_report
from app.models.defect import Defect
from app.models.execution import TestRun, TestRunCase
from app.models.test_asset import Release
from app.models.test_case import TestCase
from app.schemas.reporting import (
    FlakyTestEntry,
    FlakyTestReport,
    MilestoneRow,
    ReleaseReadinessReport,
    UpcomingMilestonesReport,
    WorkloadEntry,
    WorkloadSummary,
)
from app.services import (
    release_service,
    requirement_service,
    tester_visibility,
)
from app.services.reporting_service.common import (
    COMPLETED_RUN_CASE_STATUSES,
    _get_project_or_404,
    _require_project_scope,
    _resolve_user_names,
    _today,
    accessible_project_ids,
)
from app.services.reporting_service.execution import (
    OVERDUE_RUN_CASE_STATUSES,
)


def _release_scoped_readiness(
    db: Session, project_id: UUID, release: Release
) -> ReleaseReadinessReport:
    ids = release_service.scope_ids(db, release)
    figs = release_service.figures(db, release, ids)
    results = figs.cases
    decided = results.passed + results.failed + results.blocked + results.not_applicable
    total = decided + results.not_run
    requirements = figs.scope.requirements
    return ReleaseReadinessReport(
        project_id=project_id,
        scope="release",
        release_id=release.id,
        release_name=release.name,
        total_test_cases=figs.scope.cases,
        execution_completion_percentage=round(decided / total * 100, 1) if total else 0.0,
        pass_percentage=round(results.passed / decided * 100, 1) if decided else 0.0,
        open_defects_by_severity=figs.defects.open_by_severity,
        requirement_coverage_percentage=(
            round(figs.requirements_covered / requirements * 100, 1) if requirements else 0.0
        ),
        quarantined_count=(
            db.execute(
                select(func.count())
                .select_from(TestCase)
                .where(TestCase.id.in_(ids["cases"]), TestCase.quarantined.is_(True))
            ).scalar_one()
            if ids["cases"]
            else 0
        ),
    )


@cached_report("release_readiness")
def get_release_readiness(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    release_id: UUID | None = None,
) -> ReleaseReadinessReport:
    """PV-7.1: the underlying metrics rather than one blended score.

    Without `release_id` every figure covers the whole project (ADR-137). With one, the figures
    are the release page's own (`release_service.figures`), so the two can never disagree
    (audit F20): same scope, same open-defect and coverage rules."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if accessible is not None and project_id not in accessible:
        raise ForbiddenError("Project not accessible")
    project = _get_project_or_404(db, tenant_id, project_id)

    if release_id is not None:
        release = db.execute(
            select(Release).where(
                Release.tenant_id == tenant_id,
                Release.id == release_id,
                Release.project_id == project.id,
            )
        ).scalar_one_or_none()
        if release is None:
            raise NotFoundError("Release not found")
        return _release_scoped_readiness(db, project_id, release)

    total_test_cases = db.execute(
        select(func.count()).select_from(TestCase).where(TestCase.project_id == project_id)
    ).scalar_one()

    run_case_status_counts = dict(
        db.execute(
            select(TestRunCase.status, func.count())
            .join(TestRun, TestRun.id == TestRunCase.test_run_id)
            .where(TestRun.tenant_id == tenant_id, TestRun.project_id == project_id)
            .group_by(TestRunCase.status)
        )
        .tuples()
        .all()
    )
    total_run_cases = sum(run_case_status_counts.values())
    completed = sum(
        n for s, n in run_case_status_counts.items() if s in COMPLETED_RUN_CASE_STATUSES
    )
    passed = run_case_status_counts.get("passed", 0)
    completion_pct = round((completed / total_run_cases) * 100, 1) if total_run_cases else 0.0
    pass_pct = round((passed / completed) * 100, 1) if completed else 0.0

    open_defects = db.execute(
        select(Defect.severity, func.count())
        .where(
            Defect.tenant_id == tenant_id,
            Defect.project_id == project_id,
            Defect.status.in_(OPEN_DEFECT_STATUSES),
        )
        .group_by(Defect.severity)
    ).all()
    open_by_severity = {sev: count for sev, count in open_defects}

    coverage = requirement_service.get_coverage_report(
        db, tenant_id, role_code, user_id, project_id
    )

    return ReleaseReadinessReport(
        project_id=project_id,
        total_test_cases=total_test_cases,
        execution_completion_percentage=completion_pct,
        pass_percentage=pass_pct,
        open_defects_by_severity=open_by_severity,
        requirement_coverage_percentage=coverage.coverage_percentage,
        quarantined_count=db.execute(
            select(func.count())
            .select_from(TestCase)
            .where(TestCase.project_id == project_id, TestCase.quarantined.is_(True))
        ).scalar_one(),
    )


@cached_report("workload")
def get_workload_summary(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID
) -> WorkloadSummary:
    """PV-7.2: per-user breakdown to spot over/under-loaded testers.
    "Defects reported" rather than "assigned" -- Defect has no assignee
    field today, only reported_by."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if accessible is not None and project_id not in accessible:
        raise ForbiddenError("Project not accessible")

    assigned_tc: dict[UUID, int] = {}
    for assignee_id, count in db.execute(
        select(TestCase.assignee_id, func.count())
        .where(TestCase.project_id == project_id, TestCase.assignee_id.is_not(None))
        .group_by(TestCase.assignee_id)
    ).all():
        assigned_tc[assignee_id] = count

    pending: dict[UUID, int] = {}
    in_progress: dict[UUID, int] = {}
    for assigned_to, status, count in db.execute(
        select(TestRunCase.assigned_to, TestRunCase.status, func.count())
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .where(
            TestRun.project_id == project_id,
            TestRunCase.assigned_to.is_not(None),
            TestRunCase.status.in_(("pending", "in_progress")),
        )
        .group_by(TestRunCase.assigned_to, TestRunCase.status)
    ).all():
        if status == "pending":
            pending[assigned_to] = count
        else:
            in_progress[assigned_to] = count

    reported_open: dict[UUID, int] = {}
    for reported_by, count in db.execute(
        select(Defect.reported_by, func.count())
        .where(Defect.project_id == project_id, Defect.status.in_(OPEN_DEFECT_STATUSES))
        .group_by(Defect.reported_by)
    ).all():
        reported_open[reported_by] = count

    all_user_ids = set(assigned_tc) | set(pending) | set(in_progress) | set(reported_open)
    names = _resolve_user_names(db, all_user_ids)

    entries = [
        WorkloadEntry(
            user_id=uid,
            user_name=names.get(uid),
            assigned_test_cases=assigned_tc.get(uid, 0),
            assigned_test_run_cases_pending=pending.get(uid, 0),
            assigned_test_run_cases_in_progress=in_progress.get(uid, 0),
            defects_reported_open=reported_open.get(uid, 0),
        )
        for uid in all_user_ids
    ]
    entries.sort(key=lambda e: e.user_name or "")
    return WorkloadSummary(project_id=project_id, entries=entries)


@cached_report("flaky_tests")
def get_flaky_tests(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    limit: int = 10,
) -> FlakyTestReport:
    """PV-7.4: a test case is 'flaky' when its pass/fail verdict flips
    between consecutive runs while pinned to the SAME test_case_version_id
    -- a flip tied to a version change is a legitimate behavior change,
    not flakiness."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if accessible is not None and project_id not in accessible:
        raise ForbiddenError("Project not accessible")

    rows = db.execute(
        select(
            TestRunCase.test_case_id,
            TestCase.title,
            TestRunCase.test_case_version_id,
            TestRunCase.status,
            TestRunCase.completed_at,
            TestCase.quarantined,
        )
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .join(TestCase, TestCase.id == TestRunCase.test_case_id)
        .where(
            TestRun.project_id == project_id,
            TestRunCase.status.in_(("passed", "failed")),
            TestRunCase.completed_at.is_not(None),
        )
        .order_by(TestRunCase.test_case_id, TestRunCase.completed_at)
    ).all()

    by_case: dict[UUID, list[tuple]] = {}
    titles: dict[UUID, str] = {}
    quarantined_ids: set[UUID] = set()
    for test_case_id, title, version_id, status, _completed_at, is_quarantined in rows:
        by_case.setdefault(test_case_id, []).append((version_id, status))
        titles[test_case_id] = title
        if is_quarantined:
            quarantined_ids.add(test_case_id)

    entries = []
    for test_case_id, runs in by_case.items():
        if len(runs) < 2:
            continue
        flips = sum(
            1
            for (prev_version, prev_status), (version, status) in zip(runs, runs[1:], strict=False)
            if version == prev_version and status != prev_status
        )
        if flips == 0:
            continue
        entries.append(
            FlakyTestEntry(
                test_case_id=test_case_id,
                test_case_title=titles[test_case_id],
                run_count=len(runs),
                flip_count=flips,
                flip_rate=round(flips / (len(runs) - 1), 2),
                quarantined=test_case_id in quarantined_ids,
            )
        )

    entries.sort(key=lambda e: e.flip_rate, reverse=True)
    return FlakyTestReport(project_id=project_id, tests=entries[:limit])


OPEN_RELEASE_STATUSES = ("Planned", "In Progress")


MILESTONE_LIMIT = 10


@cached_report("upcoming_milestones")
def get_upcoming_milestones(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID
) -> UpcomingMilestonesReport:
    """Releases dated today or later that are not Released / Cancelled, plus the earliest open
    due date of each open run (run cases not yet executed). Soonest first."""
    _require_project_scope(db, tenant_id, role_code, user_id, project_id)
    today = _today()
    items: list[MilestoneRow] = []
    for rid, name, when, status in db.execute(
        select(Release.id, Release.name, Release.release_date, Release.status)
        .where(
            Release.tenant_id == tenant_id,
            Release.project_id == project_id,
            Release.release_date.is_not(None),
            Release.release_date >= today,
            or_(Release.status.is_(None), Release.status.in_(OPEN_RELEASE_STATUSES)),
        )
        .order_by(Release.release_date, Release.id)
        .limit(MILESTONE_LIMIT)
    ).all():
        items.append(
            MilestoneRow(
                kind="release",
                id=rid,
                name=name,
                milestone_date=when,
                days_until=(when - today).days,
                detail=status,
            )
        )
    run_query = (
        select(TestRun.id, TestRun.name, func.min(TestRunCase.due_date), func.count())
        .select_from(TestRunCase)
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .join(TestCase, TestCase.id == TestRunCase.test_case_id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestRun.project_id == project_id,
            TestRun.finished_at.is_(None),
            TestRunCase.due_date.is_not(None),
            TestRunCase.due_date >= today,
            TestRunCase.status.in_(OVERDUE_RUN_CASE_STATUSES),
        )
        .group_by(TestRun.id, TestRun.name)
        .order_by(func.min(TestRunCase.due_date), TestRun.id)
        .limit(MILESTONE_LIMIT)
    )
    run_query = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, run_query)
    for rid, name, when, n in db.execute(run_query).all():
        items.append(
            MilestoneRow(
                kind="run_due",
                id=rid,
                name=name,
                milestone_date=when,
                days_until=(when - today).days,
                detail=f"{n} open case{'s' if n != 1 else ''} due",
                open_cases=n,
            )
        )
    items.sort(key=lambda m: (m.milestone_date, m.kind, str(m.id)))
    return UpcomingMilestonesReport(project_id=project_id, items=items[:MILESTONE_LIMIT])
