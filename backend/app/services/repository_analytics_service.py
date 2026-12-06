"""ADR-170: repository analytics -- one read-only summary of the organization's repository and of
the work allocated from it. The repository half needs `repository.view`; the allocation and
execution half is added only for `allocation.view` and covers only the projects the caller can
see (the same rule as the allocation list and the workload)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.ttl_cache import cached_report
from app.models.allocation import TestAllocation, TestAllocationItem
from app.models.execution import TestRunCase
from app.models.project import Project
from app.models.repository import RepoDomain
from app.models.requirement import RequirementTestCaseLink
from app.models.test_case import TestCase, TestCaseVersion, TestCaseVersionStep
from app.services.allocation_service import Actor, _visible_project_ids

STALE_DAYS = 180
TOP = 10
STATUSES = ("draft", "ready_for_review", "approved", "deprecated")
RUN_STATUSES = ("pending", "in_progress", "passed", "failed", "blocked", "ignored")
OPEN = ("pending", "in_progress")


def _live_repo(stmt):
    """Live repository cases only (not deleted, not archived)."""
    return stmt.where(
        TestCase.scope == "repository",
        TestCase.deleted_at.is_(None),
        TestCase.archived_at.is_(None),
    ).execution_options(include_repository=True)


def _repository(db: Session, actor: Actor) -> dict[str, Any]:
    t = actor.tenant_id
    by_status = dict(
        db.execute(
            _live_repo(
                select(TestCase.status, func.count())
                .where(TestCase.tenant_id == t)
                .group_by(TestCase.status)
            )
        ).all()
    )
    total = sum(by_status.values())
    archived = db.execute(
        select(func.count())
        .select_from(TestCase)
        .where(
            TestCase.tenant_id == t,
            TestCase.scope == "repository",
            TestCase.deleted_at.is_(None),
            TestCase.archived_at.is_not(None),
        )
        .execution_options(include_repository=True)
    ).scalar_one()

    domain_rows = db.execute(
        _live_repo(
            select(TestCase.repo_domain_id, func.count())
            .where(TestCase.tenant_id == t)
            .group_by(TestCase.repo_domain_id)
        )
    ).all()
    names = dict(
        db.execute(select(RepoDomain.id, RepoDomain.name).where(RepoDomain.tenant_id == t)).all()
    )
    domains = sorted(
        (
            {
                "domain_id": d,
                "name": names.get(d, "Unclassified") if d else "Unclassified",
                "count": n,
            }
            for d, n in domain_rows
        ),
        key=lambda r: (-r["count"], r["name"]),
    )

    # Health, judged on the current version of each live case.
    step_count = (
        select(func.count())
        .where(TestCaseVersionStep.test_case_version_id == TestCaseVersion.id)
        .correlate(TestCaseVersion)
        .scalar_subquery()
    )
    no_result = func.btrim(func.coalesce(TestCaseVersion.expected_result, "")) == ""
    stale_before = datetime.now(UTC) - timedelta(days=STALE_DAYS)
    base = (
        select(func.count())
        .select_from(TestCase)
        .join(TestCaseVersion, TestCaseVersion.id == TestCase.current_version_id)
        .where(TestCase.tenant_id == t)
    )

    def count(*conditions) -> int:
        return db.execute(_live_repo(base.where(*conditions))).scalar_one()

    no_steps = count(step_count == 0)
    no_expected = count(no_result)
    stale = count(TestCase.status == "approved", TestCaseVersion.created_at < stale_before)
    unclassified = count(TestCase.repo_domain_id.is_(None))
    flawed = count(
        TestCase.status != "deprecated",
        (step_count == 0) | no_result | TestCase.repo_domain_id.is_(None),
    )
    live = total - by_status.get("deprecated", 0)
    health_score = 100 if live <= 0 else round(100 * (live - min(flawed, live)) / live)

    # Reuse: how often approved repository cases were allocated, and into how many projects.
    reuse_rows = db.execute(
        select(
            TestAllocationItem.repo_case_id,
            func.count(func.distinct(TestAllocationItem.allocation_id)),
            func.count(func.distinct(TestAllocation.project_id)),
        )
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .where(TestAllocationItem.tenant_id == t)
        .group_by(TestAllocationItem.repo_case_id)
    ).all()
    reuse = {r[0]: (r[1], r[2]) for r in reuse_rows}
    live_ids = (
        db.execute(
            _live_repo(
                select(TestCase.id).where(TestCase.tenant_id == t, TestCase.status == "approved")
            )
        )
        .scalars()
        .all()
    )
    unused = sum(1 for i in live_ids if i not in reuse)
    top_ids = sorted(reuse, key=lambda i: (-reuse[i][0], -reuse[i][1]))[:TOP]
    top: list[dict[str, Any]] = []
    if top_ids:
        titles = {
            r.id: (r.display_id, r.title)
            for r in db.execute(
                select(TestCase.id, TestCase.display_id, TestCase.title)
                .where(TestCase.id.in_(top_ids))
                .execution_options(include_repository=True, include_deleted=True)
            ).all()
        }
        top = [
            {
                "test_case_id": i,
                "display_id": titles.get(i, (None, "Deleted test case"))[0],
                "title": titles.get(i, (None, "Deleted test case"))[1],
                "allocations": reuse[i][0],
                "projects": reuse[i][1],
            }
            for i in top_ids
        ]
    return {
        "total": total,
        "archived": archived,
        "by_status": {s: by_status.get(s, 0) for s in STATUSES},
        "pending_approvals": by_status.get("ready_for_review", 0),
        "domains": domains,
        "health": {
            "score": health_score,
            "no_steps": no_steps,
            "no_expected_result": no_expected,
            "stale": stale,
            "stale_days": STALE_DAYS,
            "unclassified": unclassified,
            "deprecated": by_status.get("deprecated", 0),
        },
        "reuse": {
            "allocated_cases": len(reuse),
            "never_allocated": unused,
            "reuse_rate": round(100 * len(reuse) / len(live_ids)) if live_ids else 0,
            "top": top,
        },
    }


def _allocation(db: Session, actor: Actor) -> dict[str, Any]:
    t = actor.tenant_id
    visible = _visible_project_ids(db, actor)
    scope = [TestAllocation.tenant_id == t]
    if visible is not None:
        scope.append(TestAllocation.project_id.in_(visible or {UUID(int=0)}))
    allocations = dict(
        db.execute(
            select(TestAllocation.status, func.count())
            .where(*scope)
            .group_by(TestAllocation.status)
        ).all()
    )
    today = date.today()
    rows = db.execute(
        select(
            TestRunCase.status,
            TestRunCase.due_date,
            TestRunCase.assigned_to,
            TestAllocation.status,
            TestAllocationItem.project_case_id,
        )
        .select_from(TestAllocationItem)
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .where(*scope)
    ).all()
    progress = {s: 0 for s in RUN_STATUSES}
    overdue = unassigned = 0
    for status, due, assignee, alloc_status, _ in rows:
        progress[status] = progress.get(status, 0) + 1
        if alloc_status == "active" and status in OPEN:
            if due and due < today:
                overdue += 1
            if assignee is None:
                unassigned += 1
    executed = progress["passed"] + progress["failed"] + progress["blocked"]
    decided = progress["passed"] + progress["failed"]
    total = len(rows)
    # Requirement coverage: of the project copies allocated, how many are linked to a requirement.
    copy_ids = {r[4] for r in rows}
    covered = 0
    if copy_ids:
        covered = db.execute(
            select(func.count(func.distinct(RequirementTestCaseLink.test_case_id))).where(
                RequirementTestCaseLink.test_case_id.in_(copy_ids)
            )
        ).scalar_one()
    done = TestRunCase.status.in_(("passed", "failed", "blocked"))
    by_project = db.execute(
        select(
            Project.name,
            func.count(TestAllocationItem.id),
            func.count(TestAllocationItem.id).filter(done),
            func.count(TestAllocationItem.id).filter(TestRunCase.status == "passed"),
        )
        .select_from(TestAllocationItem)
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .join(Project, Project.id == TestAllocation.project_id)
        .where(*scope)
        .group_by(Project.name)
        .order_by(func.count(TestAllocationItem.id).desc(), Project.name)
        .limit(TOP)
    ).all()
    return {
        "allocations": {
            "active": allocations.get("active", 0),
            "completed": allocations.get("completed", 0),
            "cancelled": allocations.get("cancelled", 0),
        },
        "cases": total,
        "progress": progress,
        "executed": executed,
        "execution_percent": round(100 * executed / total) if total else 0,
        "pass_rate": round(100 * progress["passed"] / decided) if decided else None,
        "overdue": overdue,
        "unassigned": unassigned,
        "requirement_coverage": {
            "covered": covered,
            "total": len(copy_ids),
            "percent": round(100 * covered / len(copy_ids)) if copy_ids else None,
        },
        "projects": [
            {"project": n, "cases": c, "executed": e, "passed": p} for n, c, e, p in by_project
        ],
    }


@cached_report("repository_analytics")
def _analytics(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, permissions: frozenset[str]
) -> dict[str, Any]:
    actor = Actor(tenant_id, user_id, role_code, permissions)
    set_tenant_context(db, str(tenant_id))
    out: dict[str, Any] = {"repository": _repository(db, actor), "allocation": None}
    if "allocation.view" in permissions:
        out["allocation"] = _allocation(db, actor)
    return out


def analytics(db: Session, actor: Actor) -> dict[str, Any]:
    """ADR-186: cached for a few seconds per tenant, user, role and permission set (a write to the
    repository, its cases or the allocations drops the tenant's entry), like the report pages."""
    return _analytics(
        db, actor.tenant_id, actor.role_code, actor.user_id, frozenset(actor.permissions)
    )
