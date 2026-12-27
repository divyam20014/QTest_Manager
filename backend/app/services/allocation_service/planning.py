"""Choosing testers: distribution, current load, workload warnings, notifications and duplicates."""

from __future__ import annotations

from collections import Counter
from datetime import date
from itertools import cycle
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.allocation import (
    TestAllocation,
    TestAllocationItem,
)
from app.models.execution import TestRun, TestRunCase
from app.models.identity import User
from app.schemas.allocation import (
    AssignmentPlan,
    TesterLoad,
)
from app.services import (
    notification_service,
)
from app.services.allocation_service.common import (
    OPEN,
    Actor,
)

WARN_OVER = 40  # open cases per tester above which an allocation warns


def _open_counts(db: Session, tenant_id: UUID, user_ids: list[UUID]) -> dict[UUID, int]:
    if not user_ids:
        return {}
    rows = db.execute(
        select(TestRunCase.assigned_to, func.count(TestRunCase.id))
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestRunCase.assigned_to.in_(user_ids),
            TestRunCase.status.in_(OPEN),
            TestRun.finished_at.is_(None),
        )
        .group_by(TestRunCase.assigned_to)
    ).all()
    return {uid: n for uid, n in rows}


def _distribute(
    plan: AssignmentPlan, case_ids: list[UUID], loads: dict[UUID, int]
) -> dict[UUID, UUID | None]:
    """repository case id -> tester (None = left unassigned)."""
    if plan.strategy == "none" or not case_ids:
        return {c: None for c in case_ids}
    if plan.strategy == "manual":
        return {c: plan.manual.get(c) for c in case_ids}
    if plan.strategy == "round_robin":
        turn = cycle(plan.assignee_ids)
        return {c: next(turn) for c in case_ids}
    given: Counter[UUID] = Counter()
    result: dict[UUID, UUID | None] = {}
    for case_id in case_ids:
        pick = min(
            plan.assignee_ids,
            key=lambda u: (loads.get(u, 0) + given[u], plan.assignee_ids.index(u)),
        )
        given[pick] += 1
        result[case_id] = pick
    return result


def _plan_testers(plan: AssignmentPlan) -> list[UUID]:
    return list(dict.fromkeys([*plan.assignee_ids, *plan.manual.values()]))


def _tester_loads(
    mapping: dict[UUID, UUID | None], before: dict[UUID, int], users: dict[UUID, User]
) -> list[TesterLoad]:
    given = Counter(u for u in mapping.values() if u is not None)
    return [
        TesterLoad(
            user_id=uid,
            name=users[uid].name if uid in users else str(uid),
            given=n,
            open_before=before.get(uid, 0),
            open_after=before.get(uid, 0) + n,
        )
        for uid, n in given.items()
    ]


def _workload_warnings(loads: list[TesterLoad]) -> list[str]:
    return [
        f"{t.name} would have {t.open_after} open test cases (more than {WARN_OVER})."
        for t in loads
        if t.open_after > WARN_OVER
    ]


def _notify_assignments(
    db: Session,
    actor: Actor,
    users: dict[UUID, User],
    counts: Counter[UUID],
    run: TestRun,
    allocation_name: str,
    due: date | None,
) -> None:
    for uid, n in counts.items():
        user = users.get(uid)
        if user is None:
            continue
        when = f", due {due.isoformat()}" if due else ""
        notification_service.notify(
            db,
            actor.tenant_id,
            actor.user_id,
            uid,
            user.email,
            "run_case_assigned",
            "Test cases were allocated to you",
            f'{n} test case{"s" if n != 1 else ""} in "{allocation_name}" '
            f'(run "{run.name}"){when} were assigned to you to execute.',
            "test_run",
            run.id,
        )


def _open_duplicates(
    db: Session,
    tenant_id: UUID,
    project_id: UUID,
    pairs: set[tuple[UUID, UUID]],
    *,
    exclude_allocation_id: UUID | None = None,
) -> dict[tuple[UUID, UUID], str]:
    """(tester, repository case) pairs the tester already holds open in this project: the name
    of the active allocation where it is still to be executed (pending, in progress or blocked,
    in a run that is not finished)."""
    if not pairs:
        return {}
    stmt = (
        select(TestRunCase.assigned_to, TestAllocationItem.repo_case_id, TestAllocation.name)
        .join(TestAllocationItem, TestAllocationItem.run_case_id == TestRunCase.id)
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestAllocation.project_id == project_id,
            TestAllocation.status == "active",
            TestRun.finished_at.is_(None),
            TestRunCase.status.in_(OPEN),
            TestRunCase.assigned_to.in_({t for t, _ in pairs}),
            TestAllocationItem.repo_case_id.in_({c for _, c in pairs}),
        )
    )
    if exclude_allocation_id is not None:
        stmt = stmt.where(TestAllocation.id != exclude_allocation_id)
    return {(t, c): name for t, c, name in db.execute(stmt).all() if (t, c) in pairs}


def _duplicate_message(
    found: dict[tuple[UUID, UUID], str], users: dict[UUID, User], labels: dict[UUID, str]
) -> str:
    shown = "; ".join(
        f"{users[t].name if t in users else t} already has {labels.get(c, c)} open in '{name}'"
        for (t, c), name in list(found.items())[:5]
    )
    more = f" (and {len(found) - 5} more)" if len(found) > 5 else ""
    return f"{shown}{more}"
