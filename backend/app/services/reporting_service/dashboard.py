"""The tenant dashboard: step totals with a cached baseline, the domain split and the activity
stream."""

import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import column, func, or_, select, table
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.field_standards import (
    CLOSED_DEFECT_STATUSES,
)
from app.core.ttl_cache import cached_report
from app.models.audit import AuditLog
from app.models.defect import Defect
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.shared_step import SharedStep
from app.models.test_asset import Build, Release
from app.models.test_case import TestCase
from app.models.test_data_set import TestDataSet
from app.models.test_module import TestModule
from app.models.test_plan import TestPlan
from app.models.test_suite import TestSuite
from app.schemas.project import NO_DOMAIN
from app.schemas.reporting import (
    ActivityEntry,
    DashboardPrevious,
    DashboardSummary,
    DefectBacklogSummary,
    DomainDistributionEntry,
    ProjectStatusBreakdown,
    TestCaseSummary,
    TestRunSummary,
)
from app.services import (
    project_domains,
    tester_visibility,
)
from app.services.reporting_service.common import (
    accessible_project_ids,
)


def _step_query(
    tenant_id: UUID,
    accessible: set[UUID] | None,
    project_id: UUID | None,
    *columns: Any,
) -> Any:
    """`SELECT <columns> FROM execution_steps` restricted to recorded verdicts of
    this tenant's (non-deleted) runs in the caller's project scope (ADR-113).

    Joins steps -> run cases -> runs only; the `projects` join the report queries
    used to carry is redundant, because a run's project_id is what the scope
    filters on and a run cannot belong to another tenant's project (RLS + FKs).
    Callers add their own period filter and GROUP BY."""
    query = (
        select(*columns)
        .select_from(ExecutionStep)
        .join(TestRunCase, TestRunCase.id == ExecutionStep.test_run_case_id)
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .where(ExecutionStep.tenant_id == tenant_id, ExecutionStep.verdict.is_not(None))
    )
    if accessible is not None:
        query = query.where(TestRun.project_id.in_(accessible))
    if project_id is not None:
        query = query.where(TestRun.project_id == project_id)
    return query


_STEP_TOTALS = table(
    "step_verdict_totals",
    column("tenant_id"),
    column("project_id"),
    column("verdict"),
    column("n"),
)


# The 30-day baseline moves by about a day a day, so it is kept for this long (per worker,
# per tenant and scope) instead of being recomputed from history on every refresh.
_BASELINE_TTL_SECONDS = 900.0


_baseline_cache: dict[tuple, tuple[float, dict[str | None, int]]] = {}


def _step_counts_with_baseline(
    db: Session,
    tenant_id: UUID,
    accessible: set[UUID] | None,
    project_id: UUID | None,
    cutoff: datetime,
) -> tuple[dict[str | None, int], dict[str | None, int]]:
    """Recorded step verdicts in scope: `(counts now, counts as of cutoff)` by verdict.

    The counts now are the trigger-maintained `step_verdict_totals` (no scan of the
    steps); the baseline (steps closed on or before the cutoff) is the one figure that
    still needs history, so it is cached for `_BASELINE_TTL_SECONDS`. With report caching
    switched off (`REPORT_CACHE_TTL_SECONDS=0`) it is computed every time."""
    totals = select(_STEP_TOTALS.c.verdict, func.sum(_STEP_TOTALS.c.n)).where(
        _STEP_TOTALS.c.tenant_id == tenant_id
    )
    if accessible is not None:
        totals = totals.where(_STEP_TOTALS.c.project_id.in_(accessible))
    if project_id is not None:
        totals = totals.where(_STEP_TOTALS.c.project_id == project_id)
    counts: dict[str | None, int] = {
        verdict: int(n) for verdict, n in db.execute(totals.group_by(_STEP_TOTALS.c.verdict))
    }

    caching = get_settings().report_cache_ttl_seconds > 0
    key = (
        tenant_id,
        None if accessible is None else frozenset(accessible),
        project_id,
        cutoff.date(),
    )
    now = time.monotonic()
    hit = _baseline_cache.get(key) if caching else None
    if hit is not None and hit[0] > now:
        return counts, dict(hit[1])
    prev = {
        verdict: n
        for verdict, n in db.execute(
            _step_query(tenant_id, accessible, project_id, ExecutionStep.verdict, func.count())
            .where(ExecutionStep.closed_at <= cutoff)
            .group_by(ExecutionStep.verdict)
        )
    }
    if caching:
        if len(_baseline_cache) > 2000:
            _baseline_cache.clear()
        _baseline_cache[key] = (now + _BASELINE_TTL_SECONDS, dict(prev))
    return counts, prev


# ADR-110: KPI trend baseline = state this many days ago.
PREVIOUS_PERIOD_DAYS = 30


@cached_report("dashboard_summary")
def get_dashboard_summary(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID | None = None,
) -> DashboardSummary:
    """ADR-079: with `project_id`, every figure is narrowed to that one project (still
    intersected with what the caller may see, so a project outside their scope gives
    zeros, like the other reports)."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    project_query = select(Project).where(Project.tenant_id == tenant_id)
    if accessible is not None:
        project_query = project_query.where(Project.id.in_(accessible))
    if project_id is not None:
        project_query = project_query.where(Project.id == project_id)
    projects = list(db.execute(project_query).scalars())
    status_counts: dict[str, int] = {}
    for p in projects:
        status_counts[p.status] = status_counts.get(p.status, 0) + 1
    # "Active" = not yet Completed (ADR-038) -- the only project status that
    # represents finished work; On Track/At Risk/Delayed are all still open.
    active_projects = sum(n for status, n in status_counts.items() if status != "Completed")

    cutoff = datetime.now(UTC) - timedelta(days=PREVIOUS_PERIOD_DAYS)
    # ADR-113: one pass over the test cases gives both the current per-status counts
    # and the "as of the cutoff" baseline total (same project + visibility scope),
    # filtering on test_cases' own tenant/project columns instead of joining `projects`.
    tc_query = select(
        TestCase.status, func.count(), func.count().filter(TestCase.created_at <= cutoff)
    ).where(TestCase.tenant_id == tenant_id)
    if accessible is not None:
        tc_query = tc_query.where(TestCase.project_id.in_(accessible))
    if project_id is not None:
        tc_query = tc_query.where(TestCase.project_id == project_id)
    tc_query = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, tc_query)
    tc_counts: dict[str, int] = {}
    prev_tc_total = 0
    for tc_status, n_all, n_prev in db.execute(tc_query.group_by(TestCase.status)):
        tc_counts[tc_status] = n_all
        prev_tc_total += n_prev
    tc_total = sum(tc_counts.values())
    approved_count = tc_counts.get("approved", 0)
    approved_ratio = (approved_count / tc_total) if tc_total else 0.0

    run_query = (
        select(func.count())
        .select_from(TestRun)
        .join(Project, Project.id == TestRun.project_id)
        .where(Project.tenant_id == tenant_id, TestRun.finished_at.is_(None))
    )
    if accessible is not None:
        run_query = run_query.where(Project.id.in_(accessible))
    if project_id is not None:
        run_query = run_query.where(Project.id == project_id)
    active_runs = db.execute(run_query).scalar_one()

    # ADR-177: the current counts come from `step_verdict_totals` (kept by triggers), not a
    # scan of every step; the baseline is those totals minus the steps closed since the
    # cutoff (a short indexed range) -- the steps that were already closed by then.
    step_counts, prev_step_counts = _step_counts_with_baseline(
        db, tenant_id, accessible, project_id, cutoff
    )
    step_total = sum(step_counts.values())
    step_pass_percentage = (step_counts.get("pass", 0) / step_total) if step_total else 0.0

    # Open defects per severity and the "open as of the cutoff" baseline in one pass.
    defect_query = select(
        Defect.severity,
        func.count().filter(Defect.status.notin_(CLOSED_DEFECT_STATUSES)),
        func.count().filter(
            Defect.created_at <= cutoff,
            or_(Defect.closed_at.is_(None), Defect.closed_at > cutoff),
        ),
    ).where(Defect.tenant_id == tenant_id)
    if accessible is not None:
        defect_query = defect_query.where(Defect.project_id.in_(accessible))
    if project_id is not None:
        defect_query = defect_query.where(Defect.project_id == project_id)
    open_by_severity: dict[str, int] = {}
    prev_open_defects = 0
    for severity, n_open, n_prev_open in db.execute(defect_query.group_by(Defect.severity)):
        if n_open:
            open_by_severity[severity] = n_open
        prev_open_defects += n_prev_open

    def _scoped(q):
        if accessible is not None:
            q = q.where(Project.id.in_(accessible))
        if project_id is not None:
            q = q.where(Project.id == project_id)
        return q

    prev_runs = _scoped(
        select(func.count())
        .select_from(TestRun)
        .join(Project, Project.id == TestRun.project_id)
        .where(
            Project.tenant_id == tenant_id,
            TestRun.created_at <= cutoff,
            or_(TestRun.finished_at.is_(None), TestRun.finished_at > cutoff),
        )
    )
    prev_step_total = sum(prev_step_counts.values())
    previous = DashboardPrevious(
        days=PREVIOUS_PERIOD_DAYS,
        test_cases_total=prev_tc_total,
        active_runs=db.execute(prev_runs).scalar_one(),
        open_defects=prev_open_defects,
        step_pass_percentage=(prev_step_counts.get("pass", 0) / prev_step_total)
        if prev_step_total
        else 0.0,
        step_sample_size=prev_step_total,
    )

    return DashboardSummary(
        projects=ProjectStatusBreakdown(
            total=len(projects), active=active_projects, by_status=status_counts
        ),
        test_cases=TestCaseSummary(
            total=tc_total, approved_count=approved_count, approved_ratio=approved_ratio
        ),
        test_runs=TestRunSummary(
            active=active_runs,
            step_pass_percentage=step_pass_percentage,
            step_sample_size=step_total,
        ),
        defects=DefectBacklogSummary(
            open_by_severity=open_by_severity,
            critical_count=open_by_severity.get("Critical", 0),
        ),
        previous=previous,
    )


@cached_report("domain_distribution")
def get_domain_distribution(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID
) -> list[DomainDistributionEntry]:
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)

    # ADR-113: one grouped query per measure for ALL domains (was five domains x
    # four queries, the step-verdict one a scan of the whole run/step graph each).
    # ADR-139: every project is counted; one without a domain is grouped as NO_DOMAIN.
    domain_label: Any = func.coalesce(Project.domain, NO_DOMAIN)
    project_query = select(Project.id, domain_label).where(Project.tenant_id == tenant_id)
    if accessible is not None:
        project_query = project_query.where(Project.id.in_(accessible))
    domain_of: dict[UUID, str] = dict(db.execute(project_query).tuples().all())
    project_ids = list(domain_of)
    project_counts: dict[str, int] = {}
    for dom in domain_of.values():
        project_counts[dom] = project_counts.get(dom, 0) + 1

    tc_by_domain: dict[str, dict[str, int]] = {}
    open_defects_by_domain: dict[str, int] = {}
    steps_by_domain: dict[str, dict[str | None, int]] = {}
    if project_ids:
        for dom, tc_status, n in db.execute(
            tester_visibility.scope_case_query(
                db,
                tenant_id,
                role_code,
                user_id,
                select(domain_label, TestCase.status, func.count())
                .select_from(TestCase)
                .join(Project, Project.id == TestCase.project_id)
                .where(TestCase.project_id.in_(project_ids)),
            ).group_by(domain_label, TestCase.status)
        ):
            tc_by_domain.setdefault(dom, {})[tc_status] = n
        open_defects_by_domain = dict(
            db.execute(
                select(domain_label, func.count())
                .select_from(Defect)
                .join(Project, Project.id == Defect.project_id)
                .where(
                    Defect.project_id.in_(project_ids), Defect.status.notin_(CLOSED_DEFECT_STATUSES)
                )
                .group_by(domain_label)
            )
            .tuples()
            .all()
        )
        # Grouped by run project (no `projects` join: with it the planner picks a
        # 2 s nested loop over the 1M steps instead of a ~0.5 s hash join) and
        # folded into domains here.
        for step_project_id, verdict, n in db.execute(
            _step_query(
                tenant_id, None, None, TestRun.project_id, ExecutionStep.verdict, func.count()
            )
            .where(TestRun.project_id.in_(project_ids))
            .group_by(TestRun.project_id, ExecutionStep.verdict)
        ):
            domain_steps = steps_by_domain.setdefault(domain_of[step_project_id], {})
            domain_steps[verdict] = domain_steps.get(verdict, 0) + n

    # The organization's domains first, even when empty; then any a project still has
    # that has left the list; then the projects without one, if there are any.
    listed = project_domains.allowed_domains(db, tenant_id)
    left_over = sorted(set(project_counts) - set(listed) - {NO_DOMAIN})
    domains = listed + left_over + ([NO_DOMAIN] if NO_DOMAIN in project_counts else [])

    entries = []
    for domain in domains:
        if domain not in project_counts:
            entries.append(
                DomainDistributionEntry(
                    domain=domain,
                    project_count=0,
                    test_case_count=0,
                    approved_percentage=0.0,
                    open_defect_count=0,
                    pass_percentage=0.0,
                )
            )
            continue
        tc_counts = tc_by_domain.get(domain, {})
        tc_total = sum(tc_counts.values())
        approved_percentage = (tc_counts.get("approved", 0) / tc_total * 100) if tc_total else 0.0
        step_counts = steps_by_domain.get(domain, {})
        step_total = sum(step_counts.values())
        pass_percentage = (step_counts.get("pass", 0) / step_total * 100) if step_total else 0.0
        entries.append(
            DomainDistributionEntry(
                domain=domain,
                project_count=project_counts[domain],
                test_case_count=tc_total,
                approved_percentage=approved_percentage,
                open_defect_count=open_defects_by_domain.get(domain, 0),
                pass_percentage=pass_percentage,
            )
        )
    return entries


ACTIVITY_FEED_LIMIT = 10


# A tester's feed is filtered in Python after fetching a generous candidate
# window (below), since resolving "which project does this entity belong
# to" varies by entity_type and isn't worth a single giant UNION query at
# this feed's scale. Admin/manager-tier viewers skip this window entirely
# and query LIMIT 10 directly (see role_code branch below), so this cost is
# only paid for the tier that actually needs it.
_ACTIVITY_FEED_CANDIDATE_WINDOW = 200


# Entity types with a direct `project_id` column, keyed by their
# AuditLog.entity_type string. Typed `Any` rather than `type[DeclarativeBase]`
# since mypy can't otherwise see each concrete model's own `id`/`project_id`/
# `tenant_id` columns through a shared base-class signature.
_DIRECT_PROJECT_MODELS: dict[str, Any] = {
    "test_case": TestCase,
    "defect": Defect,
    "test_run": TestRun,
    "requirement": Requirement,
    "test_module": TestModule,
    "test_suite": TestSuite,
    "test_plan": TestPlan,
    "shared_step": SharedStep,
    "build": Build,
    "release": Release,
}


# Entity types that are tenant-wide/administrative and never belong to a
# project at all (hidden from tester-tier viewers entirely, per the user's
# confirmed decision; still visible to admin/manager-tier viewers, same as
# every other tenant-wide report in this app). "user" covers both genuine
# account-security actions (auth.login_attempted/mfa_verified/logout/
# sso_login -- already excluded for every role below by their "auth."
# action prefix, before this set is even consulted) and legitimate
# administrative actions on that same entity_type (user.created/updated/
# password_reset/gdpr_erased) -- only the latter reach this bucket, since
# the former never survive the action-prefix filter.
_NO_PROJECT_ENTITY_TYPES = frozenset(
    {
        "tenant",
        "subscription",
        "custom_field_definition",
        "user_invite",
        "role",
        "scim_token",
        "service_token",
        "status_label",
        "field_option",
        "test_case_import_batch",
        "defect_import_batch",
        "environment",
        "user",
        "session",
    }
)


def _resolve_entity_project_ids(
    db: Session, tenant_id: UUID, entries: list[tuple[str, UUID]]
) -> dict[tuple[str, UUID], UUID | None]:
    """Maps each (entity_type, entity_id) pair to its owning project id, or
    None if that entity has no project (tenant-wide/administrative, or an
    entity_type this function doesn't recognize -- treated the same, safe
    default: not visible to a tester unless they're the actor)."""
    result: dict[tuple[str, UUID], UUID | None] = {}
    ids_by_type: dict[str, set[UUID]] = {}
    for entity_type, entity_id in entries:
        ids_by_type.setdefault(entity_type, set()).add(entity_id)

    for entity_type, ids in ids_by_type.items():
        if entity_type == "project":
            for entity_id in ids:
                result[(entity_type, entity_id)] = entity_id
        elif entity_type in _DIRECT_PROJECT_MODELS:
            model = _DIRECT_PROJECT_MODELS[entity_type]
            rows = db.execute(
                select(model.id, model.project_id).where(
                    model.tenant_id == tenant_id, model.id.in_(ids)
                )
            ).all()
            for entity_id, project_id in rows:
                result[(entity_type, entity_id)] = project_id
        elif entity_type == "test_run_case":
            rows = db.execute(
                select(TestRunCase.id, TestRun.project_id)
                .join(TestRun, TestRun.id == TestRunCase.test_run_id)
                .where(TestRunCase.tenant_id == tenant_id, TestRunCase.id.in_(ids))
            ).all()
            for entity_id, project_id in rows:
                result[(entity_type, entity_id)] = project_id
        elif entity_type == "execution_step":
            rows = db.execute(
                select(ExecutionStep.id, TestRun.project_id)
                .join(TestRunCase, TestRunCase.id == ExecutionStep.test_run_case_id)
                .join(TestRun, TestRun.id == TestRunCase.test_run_id)
                .where(ExecutionStep.tenant_id == tenant_id, ExecutionStep.id.in_(ids))
            ).all()
            for entity_id, project_id in rows:
                result[(entity_type, entity_id)] = project_id
        elif entity_type == "test_data_set":
            rows = db.execute(
                select(TestDataSet.id, TestCase.project_id)
                .join(TestCase, TestCase.id == TestDataSet.test_case_id)
                .where(TestDataSet.tenant_id == tenant_id, TestDataSet.id.in_(ids))
            ).all()
            for entity_id, project_id in rows:
                result[(entity_type, entity_id)] = project_id
        else:
            # Includes _NO_PROJECT_ENTITY_TYPES and any unrecognized future
            # entity_type -- both resolve to "no project," which a tester
            # only sees if they were the actor (checked by the caller).
            for entity_id in ids:
                result[(entity_type, entity_id)] = None

    return result


def get_activity_stream(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID | None = None,
) -> list[ActivityEntry]:
    base_query = (
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(
            AuditLog.tenant_id == tenant_id,
            # auth.* actions (login, MFA, logout, SSO login, session
            # revocation) are account/session-security events, never
            # "work activity" -- excluded for every role, not just
            # narrowed by tier below. Every entity_type="session" row in
            # this app is written exclusively as auth.session_revoked
            # (see auth_service.py), so this one prefix check also
            # fully covers that entity_type with no separate clause.
            ~AuditLog.action.startswith("auth."),
        )
        .order_by(AuditLog.created_at.desc())
    )

    if project_id is not None:
        # ADR-079: only events whose entity belongs to this project, found by resolving the
        # latest tenant events to their projects (audit rows carry no project id). A
        # project the caller may not see has no visible activity.
        scope = accessible_project_ids(db, tenant_id, role_code, user_id)
        if scope is not None and project_id not in scope:
            return []
        window = db.execute(base_query.limit(_ACTIVITY_FEED_CANDIDATE_WINDOW)).all()
        owner_of = _resolve_entity_project_ids(
            db, tenant_id, [(log.entity_type, log.entity_id) for log, _ in window]
        )
        in_project = [
            (log, name)
            for log, name in window
            if owner_of.get((log.entity_type, log.entity_id)) == project_id
        ]
        return [
            ActivityEntry(
                user_name=name,
                action=log.action,
                entity_type=log.entity_type,
                entity_id=log.entity_id,
                created_at=log.created_at,
            )
            for log, name in in_project[:ACTIVITY_FEED_LIMIT]
        ]
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if accessible is None:
        # Admin/manager-tier: tenant-wide visibility of work activity,
        # same as every other report in this app -- the universal
        # account-security exclusion above still applies.
        rows = db.execute(base_query.limit(ACTIVITY_FEED_LIMIT)).all()
        return [
            ActivityEntry(
                user_name=user_name,
                action=log.action,
                entity_type=log.entity_type,
                entity_id=log.entity_id,
                created_at=log.created_at,
            )
            for log, user_name in rows
        ]

    # Tester-tier: fetch a generous candidate window, then keep only rows
    # the viewer themself performed, or whose entity belongs to a project
    # they have access to. Tenant-wide administrative entity types (no
    # project at all) are hidden unless the viewer was the actor.
    candidates = db.execute(base_query.limit(_ACTIVITY_FEED_CANDIDATE_WINDOW)).all()
    project_by_entity = _resolve_entity_project_ids(
        db, tenant_id, [(log.entity_type, log.entity_id) for log, _ in candidates]
    )

    entries: list[ActivityEntry] = []
    for log, user_name in candidates:
        if len(entries) >= ACTIVITY_FEED_LIMIT:
            break
        if log.user_id == user_id:
            visible = True
        else:
            entity_project_id = project_by_entity.get((log.entity_type, log.entity_id))
            visible = entity_project_id is not None and entity_project_id in accessible
        if visible:
            entries.append(
                ActivityEntry(
                    user_name=user_name,
                    action=log.action,
                    entity_type=log.entity_type,
                    entity_id=log.entity_id,
                    created_at=log.created_at,
                )
            )
    return entries
