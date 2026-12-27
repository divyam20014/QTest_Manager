"""Reading allocations and groups: progress, summaries, one allocation, lists and groups."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import (
    NotFoundError,
)
from app.models.allocation import (
    TestAllocation,
    TestAllocationAssignment,
    TestAllocationGroup,
    TestAllocationItem,
)
from app.models.execution import TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.repository_suite import RepoSuite
from app.models.test_case import TestCase, TestCaseVersion
from app.schemas.allocation import (
    AllocationDetail,
    AllocationList,
    AllocationSummary,
    GroupDetail,
    ItemOut,
    Progress,
)
from app.services import test_case_service as tcs
from app.services.allocation_service.common import (
    _ALL,
    OPEN,
    Actor,
    _get,
    _visible_project_ids,
)


def _progress(rows: list[Any], today: date) -> Progress:
    counts = Counter(r.status for r in rows)
    return Progress(
        total=len(rows),
        pending=counts["pending"],
        in_progress=counts["in_progress"],
        passed=counts["passed"],
        failed=counts["failed"],
        blocked=counts["blocked"],
        ignored=counts["ignored"],
        unassigned=sum(1 for r in rows if r.assigned_to is None and r.status in OPEN),
        overdue=sum(1 for r in rows if r.due_date and r.due_date < today and r.status in OPEN),
    )


def _summaries(
    db: Session, tenant_id: UUID, allocations: list[TestAllocation]
) -> list[AllocationSummary]:
    if not allocations:
        return []
    ids = [a.id for a in allocations]
    rows = db.execute(
        select(
            TestAllocationItem.allocation_id,
            TestRunCase.status,
            TestRunCase.assigned_to,
            TestRunCase.due_date,
            User.name,
        )
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .outerjoin(User, User.id == TestRunCase.assigned_to)
        .where(TestAllocationItem.tenant_id == tenant_id, TestAllocationItem.allocation_id.in_(ids))
    ).all()
    by_alloc: dict[UUID, list[Any]] = {i: [] for i in ids}
    for r in rows:
        by_alloc[r.allocation_id].append(r)
    projects = {
        p.id: p.name
        for p in db.execute(
            select(Project).where(Project.id.in_({a.project_id for a in allocations}))
        ).scalars()
    }
    creators = {
        u.id: u.name
        for u in db.execute(
            select(User).where(User.id.in_({a.created_by for a in allocations}))
        ).scalars()
    }
    today = date.today()
    return [
        AllocationSummary(
            id=a.id,
            project_id=a.project_id,
            project_name=projects.get(a.project_id),
            name=a.name,
            status=a.status,
            priority=a.priority,
            start_date=a.start_date,
            due_date=a.due_date,
            test_run_id=a.test_run_id,
            created_by=a.created_by,
            created_by_name=creators.get(a.created_by),
            created_at=a.created_at,
            progress=_progress(by_alloc[a.id], today),
            testers=sorted({r.name for r in by_alloc[a.id] if r.name}),
            group_id=a.group_id,
            allow_claim=a.allow_claim,
            claim_cap=a.claim_cap,
            completed_at=a.completed_at,
        )
        for a in allocations
    ]


def get_allocation(db: Session, actor: Actor, allocation_id: UUID) -> AllocationDetail:
    from app.core.db import set_tenant_context

    set_tenant_context(db, str(actor.tenant_id))  # the caller may just have committed
    allocation = _get(db, actor, allocation_id)
    summary = _summaries(db, actor.tenant_id, [allocation])[0]
    repo = aliased(TestCase)
    repo_version = aliased(TestCaseVersion)
    rows = db.execute(
        select(
            TestAllocationItem,
            TestRunCase,
            repo,
            repo_version.version_number,
            User.name,
            RepoSuite.name,
        )
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .join(repo, repo.id == TestAllocationItem.repo_case_id)
        .outerjoin(repo_version, repo_version.id == repo.current_version_id)
        .outerjoin(User, User.id == TestRunCase.assigned_to)
        .outerjoin(RepoSuite, RepoSuite.id == TestAllocationItem.suite_id)
        .where(TestAllocationItem.allocation_id == allocation.id)
        .order_by(repo.display_seq, TestAllocationItem.id)
        .execution_options(**_ALL)
    ).all()
    counts = Counter(
        a_id
        for (a_id,) in db.execute(
            select(TestAllocationAssignment.allocation_item_id).where(
                TestAllocationAssignment.tenant_id == actor.tenant_id,
                TestAllocationAssignment.allocation_item_id.in_([r[0].id for r in rows]),
            )
        ).all()
    )
    today = date.today()
    items = [
        ItemOut(
            id=item.id,
            repo_case_id=item.repo_case_id,
            repo_display_id=case.display_id,
            title=case.title,
            repo_case_version=item.repo_case_version,
            repo_current_version=current,
            suite_id=item.suite_id,
            suite_name=suite_name,
            suite_version=item.suite_version,
            project_case_id=item.project_case_id,
            run_case_id=item.run_case_id,
            status=run_case.status,
            assignee_id=run_case.assigned_to,
            assignee_name=assignee,
            due_date=run_case.due_date,
            executed_at=run_case.executed_at,
            overdue=bool(
                run_case.due_date and run_case.due_date < today and run_case.status in OPEN
            ),
            assignments=counts.get(item.id, 0),
        )
        for item, run_case, case, current, assignee, suite_name in rows
    ]
    return AllocationDetail(**summary.model_dump(), note=allocation.note, items=items)


def list_allocations(
    db: Session,
    actor: Actor,
    *,
    project_id: UUID | None,
    status: str | None,
    assignee_id: UUID | None,
    group_id: UUID | None = None,
    suite_id: UUID | None = None,
    search: str | None,
    page: int,
    page_size: int,
) -> AllocationList:
    page_size = min(max(page_size, 1), 100)
    page = max(page, 1)
    stmt = select(TestAllocation).where(TestAllocation.tenant_id == actor.tenant_id)
    visible = _visible_project_ids(db, actor)
    if visible is not None:
        stmt = stmt.where(TestAllocation.project_id.in_(visible or {UUID(int=0)}))
    if project_id:
        stmt = stmt.where(TestAllocation.project_id == project_id)
    if group_id:
        stmt = stmt.where(TestAllocation.group_id == group_id)
    if suite_id:
        stmt = stmt.where(
            TestAllocation.id.in_(
                select(TestAllocationItem.allocation_id).where(
                    TestAllocationItem.suite_id == suite_id
                )
            )
        )
    if status:
        stmt = stmt.where(TestAllocation.status == status)
    if search and search.strip():
        stmt = stmt.where(TestAllocation.name.ilike(tcs._like_pattern(search.strip()), escape="\\"))
    if assignee_id:
        stmt = stmt.where(
            TestAllocation.id.in_(
                select(TestAllocationItem.allocation_id)
                .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
                .where(TestRunCase.assigned_to == assignee_id)
            )
        )
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(TestAllocation.created_at.desc(), TestAllocation.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return AllocationList(
        items=_summaries(db, actor.tenant_id, list(rows)),
        total=total,
        page=page,
        page_size=page_size,
    )


def _group(db: Session, actor: Actor, group_id: UUID, *, lock: bool = False) -> TestAllocationGroup:
    stmt = select(TestAllocationGroup).where(
        TestAllocationGroup.tenant_id == actor.tenant_id, TestAllocationGroup.id == group_id
    )
    if lock:
        stmt = stmt.with_for_update()
    group = db.execute(stmt).scalar_one_or_none()
    visible = _visible_project_ids(db, actor)
    if group is None or (visible is not None and group.project_id not in visible):
        raise NotFoundError("Allocation group not found")
    return group


def _members(db: Session, actor: Actor, group: TestAllocationGroup) -> list[TestAllocation]:
    return list(
        db.execute(
            select(TestAllocation)
            .where(TestAllocation.tenant_id == actor.tenant_id, TestAllocation.group_id == group.id)
            .order_by(TestAllocation.created_at, TestAllocation.name)
        ).scalars()
    )


def get_group(db: Session, actor: Actor, group_id: UUID) -> GroupDetail:
    from app.core.db import set_tenant_context

    set_tenant_context(db, str(actor.tenant_id))  # the caller may just have committed
    group = _group(db, actor, group_id)
    members = _summaries(db, actor.tenant_id, _members(db, actor, group))
    total: Counter[str] = Counter()
    for m in members:
        total.update(m.progress.model_dump())
    project = db.execute(select(Project).where(Project.id == group.project_id)).scalar_one()
    creator = db.execute(select(User).where(User.id == group.created_by)).scalar_one_or_none()
    return GroupDetail(
        id=group.id,
        name=group.name,
        project_id=group.project_id,
        project_name=project.name,
        created_by_name=creator.name if creator else None,
        created_at=group.created_at,
        status=(
            "active"
            if any(m.status == "active" for m in members)
            else "completed"
            if any(m.status == "completed" for m in members)
            else "cancelled"
        ),
        case_count=members[0].progress.total if members else 0,
        progress=Progress(**total),
        members=members,
    )
