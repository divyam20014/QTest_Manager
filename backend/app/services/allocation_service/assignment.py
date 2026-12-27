"""Assigning and reassigning test cases, the assignment history, eligible testers and workload."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, aliased

from app.core.audit import record_audit_event
from app.core.errors import (
    ForbiddenError,
    ValidationAppError,
)
from app.models.allocation import (
    TestAllocation,
    TestAllocationAssignment,
    TestAllocationItem,
    TestAllocationReminder,
)
from app.models.execution import TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project, ProjectMember
from app.models.test_case import TestCase
from app.schemas.allocation import (
    AssignRequest,
    ChangeResult,
    HistoryEntry,
    Problem,
    ReassignRequest,
    TesterOut,
    WorkloadOut,
    WorkloadRow,
)
from app.services import (
    notification_service,
)
from app.services.allocation_service import planning
from app.services.allocation_service.common import (
    _ALL,
    DONE,
    OPEN,
    Actor,
    _can_execute,
    _get,
    _project,
    _validate_testers,
    _visible_project_ids,
    _writable,
)
from app.services.allocation_service.planning import (
    _distribute,
    _notify_assignments,
    _open_counts,
    _open_duplicates,
    _plan_testers,
)
from app.services.allocation_service.read import (
    get_allocation,
)


def _targets(
    db: Session, actor: Actor, allocation: TestAllocation, item_ids: list[UUID] | None
) -> list[tuple[TestAllocationItem, TestRunCase, TestCase]]:
    repo = aliased(TestCase)
    stmt = (
        select(TestAllocationItem, TestRunCase, repo)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .join(repo, repo.id == TestAllocationItem.repo_case_id)
        .where(TestAllocationItem.allocation_id == allocation.id)
        .order_by(repo.display_seq, TestAllocationItem.id)
        .execution_options(**_ALL)
    )
    if item_ids is not None:
        stmt = stmt.where(TestAllocationItem.id.in_(item_ids))
    rows = [(i, rc, c) for i, rc, c in db.execute(stmt).all()]
    if item_ids is not None:
        missing = set(item_ids) - {i.id for i, _, _ in rows}
        if missing:
            raise ValidationAppError(
                f"{len(missing)} item(s) are not part of this allocation",
                fields={"item_ids": "unknown"},
            )
    return rows


def _current_assignment(db: Session, item_id: UUID) -> TestAllocationAssignment | None:
    return db.execute(
        select(TestAllocationAssignment).where(
            TestAllocationAssignment.allocation_item_id == item_id,
            TestAllocationAssignment.ended_at.is_(None),
        )
    ).scalar_one_or_none()


def _apply(
    db: Session,
    actor: Actor,
    allocation: TestAllocation,
    run: TestRun,
    chosen: list[tuple[TestAllocationItem, TestRunCase, TestCase]],
    mapping: dict[UUID, UUID | None],
    users: dict[UUID, User],
    reason: str | None,
    end_reason: str,
) -> tuple[int, list[Problem], Counter[UUID], Counter[UUID]]:
    now = datetime.now(UTC)
    changed = 0
    skipped: list[Problem] = []
    given: Counter[UUID] = Counter()
    taken: Counter[UUID] = Counter()
    for item, run_case, repo_case in chosen:
        target = mapping.get(repo_case.id)
        if target is None and end_reason != "unassigned":
            skipped.append(
                Problem(
                    test_case_id=repo_case.id,
                    display_id=repo_case.display_id,
                    message="No tester was chosen for it",
                )
            )
            continue
        current = _current_assignment(db, item.id)
        if current is not None and current.assignee_id == target:
            skipped.append(
                Problem(
                    test_case_id=repo_case.id,
                    display_id=repo_case.display_id,
                    message="Already with that tester",
                )
            )
            continue
        if current is not None:
            current.ended_at = now
            current.end_reason = end_reason
            taken[current.assignee_id] += 1
        if target is not None:
            db.add(
                TestAllocationAssignment(
                    tenant_id=actor.tenant_id,
                    allocation_item_id=item.id,
                    assignee_id=target,
                    assigned_by=actor.user_id,
                    reason=reason,
                )
            )
            given[target] += 1
        db.flush()
        run_case.assigned_to = target
        db.execute(
            delete(TestAllocationReminder).where(TestAllocationReminder.run_case_id == run_case.id)
        )
        changed += 1
    return changed, skipped, given, taken


def _eligible(
    chosen: list[tuple[TestAllocationItem, TestRunCase, TestCase]], skipped: list[Problem]
) -> list[tuple[TestAllocationItem, TestRunCase, TestCase]]:
    """Cases that have been executed (or ignored) stay with whoever did them."""
    keep = []
    for item, rc, case in chosen:
        if rc.status in DONE:
            skipped.append(
                Problem(
                    test_case_id=case.id,
                    display_id=case.display_id,
                    message=f"Already {rc.status.replace('_', ' ')}; it keeps its tester",
                )
            )
        else:
            keep.append((item, rc, case))
    return keep


def _without_duplicates(
    db: Session,
    actor: Actor,
    allocation: TestAllocation,
    chosen: list[tuple[TestAllocationItem, TestRunCase, TestCase]],
    mapping: dict[UUID, UUID | None],
    users: dict[UUID, User],
    skipped: list[Problem],
) -> list[tuple[TestAllocationItem, TestRunCase, TestCase]]:
    """Drops the items whose new tester already holds the same repository case open in another
    allocation of the project (reported as skipped)."""
    pairs = {(t, c.id) for _i, _r, c in chosen if (t := mapping.get(c.id)) is not None}
    found = _open_duplicates(
        db, actor.tenant_id, allocation.project_id, pairs, exclude_allocation_id=allocation.id
    )
    keep = []
    for item, rc, case in chosen:
        tester = mapping.get(case.id)
        where = found.get((tester, case.id)) if tester is not None else None
        if where is None:
            keep.append((item, rc, case))
            continue
        name = users[tester].name if tester in users else "The tester"
        skipped.append(
            Problem(
                test_case_id=case.id,
                display_id=case.display_id,
                message=f"{name} already has it open in '{where}'",
            )
        )
    return keep


def assign(db: Session, actor: Actor, allocation_id: UUID, req: AssignRequest) -> ChangeResult:
    if "allocation.assign" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.assign")
    if req.assignment.strategy == "none":
        raise ValidationAppError("Choose how to give them out")
    allocation, project, run = _writable(db, actor, allocation_id)
    users = _validate_testers(db, actor.tenant_id, project, _plan_testers(req.assignment))
    skipped: list[Problem] = []
    chosen = _eligible(_targets(db, actor, allocation, req.item_ids), skipped)
    open_items = []
    for item, rc, case in chosen:
        if _current_assignment(db, item.id) is not None:
            skipped.append(
                Problem(
                    test_case_id=case.id,
                    display_id=case.display_id,
                    message="Already assigned; use reassign to move it",
                )
            )
        else:
            open_items.append((item, rc, case))
    before = _open_counts(db, actor.tenant_id, _plan_testers(req.assignment))
    mapping = _distribute(req.assignment, [c.id for _, _, c in open_items], before)
    open_items = _without_duplicates(db, actor, allocation, open_items, mapping, users, skipped)
    changed, more, given, _taken = _apply(
        db, actor, allocation, run, open_items, mapping, users, None, "unassigned"
    )
    skipped += more
    if changed == 0:
        db.rollback()
        raise ValidationAppError(
            "Nothing was assigned: "
            + ("; ".join(p.message for p in skipped[:3]) or "no open test cases")
        )
    _notify_assignments(db, actor, users, given, run, allocation.name, allocation.due_date)
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.assigned",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={
            "changed": changed,
            "strategy": req.assignment.strategy,
            "testers": [str(u) for u in given],
        },
    )
    aid = allocation.id
    db.commit()
    return ChangeResult(changed=changed, skipped=skipped, allocation=get_allocation(db, actor, aid))


def reassign(db: Session, actor: Actor, allocation_id: UUID, req: ReassignRequest) -> ChangeResult:
    if "allocation.reassign" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.reassign")
    allocation, project, run = _writable(db, actor, allocation_id)
    users = _validate_testers(db, actor.tenant_id, project, _plan_testers(req.assignment))
    skipped: list[Problem] = []
    rows = _targets(db, actor, allocation, req.item_ids)
    if req.item_ids is None and req.from_user_id is not None:
        rows = [(i, rc, c) for i, rc, c in rows if rc.assigned_to == req.from_user_id]
    chosen = _eligible(rows, skipped)
    if not chosen:
        raise ValidationAppError("There are no open test cases to move")
    unassign = req.assignment.strategy == "none"
    before = _open_counts(db, actor.tenant_id, _plan_testers(req.assignment))
    mapping = _distribute(req.assignment, [c.id for _, _, c in chosen], before)
    chosen = _without_duplicates(db, actor, allocation, chosen, mapping, users, skipped)
    changed, more, given, taken = _apply(
        db,
        actor,
        allocation,
        run,
        chosen,
        mapping,
        users,
        req.reason,
        "unassigned" if unassign else "reassigned",
    )
    skipped += more
    if changed == 0:
        db.rollback()
        raise ValidationAppError(
            "Nothing was moved: " + ("; ".join(p.message for p in skipped[:3]) or "no change")
        )
    _notify_assignments(db, actor, users, given, run, allocation.name, allocation.due_date)
    former = (
        {u.id: u for u in db.execute(select(User).where(User.id.in_(list(taken)))).scalars()}
        if taken
        else {}
    )
    for uid, n in taken.items():
        user = former.get(uid)
        if user is not None:
            notification_service.notify(
                db,
                actor.tenant_id,
                actor.user_id,
                uid,
                user.email,
                "run_case_assigned",
                "Test cases were taken off you",
                f'{n} test case{"s" if n != 1 else ""} in "{allocation.name}" '
                "were given to someone else.",
                "test_run",
                run.id,
            )
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.reassigned",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={
            "changed": changed,
            "strategy": req.assignment.strategy,
            "from": [str(u) for u in taken],
            "to": [str(u) for u in given],
            **({"reason": req.reason} if req.reason else {}),
        },
    )
    aid = allocation.id
    db.commit()
    return ChangeResult(changed=changed, skipped=skipped, allocation=get_allocation(db, actor, aid))


def history(db: Session, actor: Actor, allocation_id: UUID) -> list[HistoryEntry]:
    allocation = _get(db, actor, allocation_id)
    repo = aliased(TestCase)
    assignee = aliased(User)
    by = aliased(User)
    rows = db.execute(
        select(TestAllocationAssignment, repo.display_id, repo.title, assignee.name, by.name)
        .join(
            TestAllocationItem, TestAllocationItem.id == TestAllocationAssignment.allocation_item_id
        )
        .join(repo, repo.id == TestAllocationItem.repo_case_id)
        .outerjoin(assignee, assignee.id == TestAllocationAssignment.assignee_id)
        .outerjoin(by, by.id == TestAllocationAssignment.assigned_by)
        .where(TestAllocationItem.allocation_id == allocation.id)
        .order_by(TestAllocationAssignment.assigned_at.desc(), TestAllocationAssignment.id)
        .execution_options(**_ALL)
    ).all()
    return [
        HistoryEntry(
            item_id=a.allocation_item_id,
            repo_display_id=display,
            title=title,
            assignee_id=a.assignee_id,
            assignee_name=assignee_name,
            assigned_by=a.assigned_by,
            assigned_by_name=by_name,
            assigned_at=a.assigned_at,
            ended_at=a.ended_at,
            end_reason=a.end_reason,
            reason=a.reason,
        )
        for a, display, title, assignee_name, by_name in rows
    ]


def eligible_testers(db: Session, actor: Actor, project_id: UUID) -> list[TesterOut]:
    """The members of the project who may execute tests there, with their open work."""
    project = _project(db, actor, project_id, writable=False)
    member_ids = set(
        db.execute(
            select(ProjectMember.user_id).where(ProjectMember.project_id == project.id)
        ).scalars()
    )
    if project.owner_id:
        member_ids.add(project.owner_id)
    users = [
        u
        for u in db.execute(
            select(User)
            .where(
                User.tenant_id == actor.tenant_id, User.id.in_(member_ids), User.is_active.is_(True)
            )
            .order_by(func.lower(User.name))
        ).scalars()
        if _can_execute(db, actor.tenant_id, project, u)
    ]
    ids = [u.id for u in users]
    open_counts = _open_counts(db, actor.tenant_id, ids)
    today = date.today()
    overdue: dict[UUID, int] = {
        uid: n
        for uid, n in db.execute(
            select(TestRunCase.assigned_to, func.count(TestRunCase.id))
            .join(TestRun, TestRun.id == TestRunCase.test_run_id)
            .where(
                TestRunCase.tenant_id == actor.tenant_id,
                TestRunCase.assigned_to.in_(ids or [UUID(int=0)]),
                TestRunCase.status.in_(OPEN),
                TestRunCase.due_date < today,
                TestRun.finished_at.is_(None),
            )
            .group_by(TestRunCase.assigned_to)
        ).all()
    }
    return [
        TesterOut(
            user_id=u.id,
            name=u.name,
            email=u.email,
            open_cases=open_counts.get(u.id, 0),
            overdue=overdue.get(u.id, 0),
        )
        for u in users
    ]


def workload(db: Session, actor: Actor, project_id: UUID | None) -> WorkloadOut:
    """Open, overdue and finished work per tester across the runs of the projects the caller can
    see (one project when `project_id` is given). It counts every assigned run case, not only
    those from allocations, because that is the tester's real load."""
    if project_id is not None:
        _project(db, actor, project_id, writable=False)
    visible = _visible_project_ids(db, actor)
    today = date.today()
    horizon = today + timedelta(days=7)
    since = datetime.now(UTC) - timedelta(days=30)
    stmt = (
        select(
            TestRunCase.assigned_to,
            TestRunCase.status,
            TestRunCase.due_date,
            TestRunCase.executed_at,
            TestRun.project_id,
            TestRun.finished_at,
        )
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .where(TestRunCase.tenant_id == actor.tenant_id, TestRunCase.assigned_to.is_not(None))
    )
    if project_id is not None:
        stmt = stmt.where(TestRun.project_id == project_id)
    elif visible is not None:
        stmt = stmt.where(TestRun.project_id.in_(visible or {UUID(int=0)}))
    rows = db.execute(stmt).all()
    per: dict[UUID, dict[str, Any]] = {}
    for r in rows:
        bucket = per.setdefault(
            r.assigned_to,
            {"open": 0, "in_progress": 0, "overdue": 0, "week": 0, "done": 0, "projects": set()},
        )
        live = r.status in OPEN and r.finished_at is None
        if live:
            bucket["open"] += 1
            bucket["projects"].add(r.project_id)
            if r.status == "in_progress":
                bucket["in_progress"] += 1
            if r.due_date and r.due_date < today:
                bucket["overdue"] += 1
            elif r.due_date and r.due_date <= horizon:
                bucket["week"] += 1
        if r.status in ("passed", "failed") and r.executed_at and r.executed_at >= since:
            bucket["done"] += 1
    if project_id is not None:
        for t in eligible_testers(db, actor, project_id):
            per.setdefault(
                t.user_id,
                {
                    "open": 0,
                    "in_progress": 0,
                    "overdue": 0,
                    "week": 0,
                    "done": 0,
                    "projects": set(),
                },
            )
    user_ids = list(per)
    names = {
        u.id: u.name
        for u in db.execute(select(User).where(User.id.in_(user_ids or [UUID(int=0)]))).scalars()
    }
    project_ids = {p for b in per.values() for p in b["projects"]}
    project_names = {
        p.id: p.name
        for p in db.execute(
            select(Project).where(Project.id.in_(project_ids or {UUID(int=0)}))
        ).scalars()
    }
    allocations: dict[UUID, int] = {
        uid: n
        for uid, n in db.execute(
            select(
                TestAllocationAssignment.assignee_id,
                func.count(func.distinct(TestAllocationItem.allocation_id)),
            )
            .join(
                TestAllocationItem,
                TestAllocationItem.id == TestAllocationAssignment.allocation_item_id,
            )
            .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
            .where(
                TestAllocationAssignment.tenant_id == actor.tenant_id,
                TestAllocationAssignment.ended_at.is_(None),
                TestAllocation.status == "active",
            )
            .group_by(TestAllocationAssignment.assignee_id)
        ).all()
    }
    out = [
        WorkloadRow(
            user_id=uid,
            name=names.get(uid, str(uid)),
            projects=sorted(project_names.get(p, "") for p in b["projects"]),
            open_cases=b["open"],
            in_progress=b["in_progress"],
            overdue=b["overdue"],
            due_this_week=b["week"],
            completed_30d=b["done"],
            allocations=allocations.get(uid, 0),
        )
        for uid, b in per.items()
    ]
    out.sort(key=lambda w: (-w.open_cases, w.name.lower()))
    # `warn_over` is read from `planning` on each call, so a test that changes the threshold
    # there is seen here too.
    return WorkloadOut(testers=out, warn_over=planning.WARN_OVER)
