"""Updating and cancelling allocations, releasing work, reminders, and reacting to a run finishing
or reopening."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import (
    ConflictError,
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
from app.models.project import Project
from app.schemas.allocation import (
    AllocationDetail,
    AllocationUpdate,
    GroupDetail,
)
from app.services import (
    execution_service,
    notification_service,
)
from app.services.allocation_service.assignment import (
    _current_assignment,
)
from app.services.allocation_service.common import (
    DONE,
    OPEN,
    Actor,
    _project,
    _writable,
)
from app.services.allocation_service.read import (
    _group,
    _members,
    get_allocation,
    get_group,
)


def update_allocation(
    db: Session, actor: Actor, allocation_id: UUID, req: AllocationUpdate
) -> AllocationDetail:
    if "allocation.create" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.create")
    allocation, _project_row, _run = _writable(db, actor, allocation_id)
    changes = req.model_dump(exclude_unset=True)
    start = changes.get("start_date", allocation.start_date)
    due = changes.get("due_date", allocation.due_date)
    if start and due and due < start:
        raise ValidationAppError(
            "The due date is before the start date", fields={"due_date": "range"}
        )
    for key in ("name", "priority", "note"):
        if key in changes and changes[key] is not None:
            setattr(allocation, key, changes[key])
    if changes.get("allow_claim") is not None:
        allocation.allow_claim = changes["allow_claim"]
    if "claim_cap" in changes:
        allocation.claim_cap = changes["claim_cap"]
    if "note" in changes:
        allocation.note = changes["note"]
    if "start_date" in changes:
        allocation.start_date = changes["start_date"]
    if "due_date" in changes:
        allocation.due_date = changes["due_date"]
        # the testers' due dates follow, for the cases not yet executed
        for rc in db.execute(
            select(TestRunCase)
            .join(TestAllocationItem, TestAllocationItem.run_case_id == TestRunCase.id)
            .where(
                TestAllocationItem.allocation_id == allocation.id,
                TestRunCase.status.in_(OPEN),
            )
        ).scalars():
            rc.due_date = changes["due_date"]
            db.execute(
                delete(TestAllocationReminder).where(TestAllocationReminder.run_case_id == rc.id)
            )
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.updated",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={k: (str(v) if v is not None else None) for k, v in changes.items()},
    )
    aid = allocation.id
    db.commit()
    return get_allocation(db, actor, aid)


def _cancel_one(db: Session, actor: Actor, allocation: TestAllocation) -> int:
    """Cancels an allocation in the caller's transaction; returns the cases released."""
    now = datetime.now(UTC)
    allocation.status = "cancelled"
    allocation.cancelled_at = now
    allocation.cancelled_by = actor.user_id
    released = 0
    rows = db.execute(
        select(TestAllocationItem, TestRunCase)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .where(TestAllocationItem.allocation_id == allocation.id)
    ).all()
    for item, run_case in rows:
        if run_case.status == "pending" and run_case.started_at is None:
            run_case.status = "ignored"  # never started: nothing to execute any more
            released += 1
        current = db.execute(
            select(TestAllocationAssignment).where(
                TestAllocationAssignment.allocation_item_id == item.id,
                TestAllocationAssignment.ended_at.is_(None),
            )
        ).scalar_one_or_none()
        if current is not None and run_case.status in DONE:
            current.ended_at = now
            current.end_reason = "cancelled"
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.cancelled",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={"released_cases": released},
    )
    return released


def cancel_allocation(db: Session, actor: Actor, allocation_id: UUID) -> AllocationDetail:
    if "allocation.create" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.create")
    allocation, _p, _r = _writable(db, actor, allocation_id)
    _cancel_one(db, actor, allocation)
    aid = allocation.id
    db.commit()
    return get_allocation(db, actor, aid)


def release_work(
    db: Session,
    tenant_id: UUID,
    actor_user_id: UUID | None,
    user_id: UUID,
    *,
    project_id: UUID | None,
    why: str,
) -> int:
    """Takes a tester's open allocated work off them (one project, or every project when
    `project_id` is None): their open run cases in active allocations whose run is not finished
    become unassigned, their assignments end, and whoever allocated each one is told. Executed
    cases stay with the tester. In the caller's transaction, no commit; returns the cases
    released."""
    stmt = (
        select(TestAllocationItem, TestRunCase, TestAllocation, TestRun)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .join(TestRun, TestRun.id == TestAllocation.test_run_id)
        .join(Project, Project.id == TestAllocation.project_id)
        .where(
            TestAllocationItem.tenant_id == tenant_id,
            TestRunCase.assigned_to == user_id,
            TestRunCase.status.in_(OPEN),
            TestAllocation.status == "active",
            TestRun.finished_at.is_(None),
            Project.archived_at.is_(None),  # an archived project is read-only (ADR-140)
        )
    )
    if project_id is not None:
        stmt = stmt.where(TestAllocation.project_id == project_id)
    rows = db.execute(stmt).all()
    if not rows:
        return 0
    now = datetime.now(UTC)
    per_allocation: dict[UUID, list[Any]] = {}
    for item, run_case, allocation, run in rows:
        current = _current_assignment(db, item.id)
        if current is not None:
            current.ended_at = now
            current.end_reason = "unassigned"
            current.reason = why
        run_case.assigned_to = None
        db.execute(
            delete(TestAllocationReminder).where(TestAllocationReminder.run_case_id == run_case.id)
        )
        per_allocation.setdefault(allocation.id, []).append((allocation, run))
    person = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    who = person.name if person else "A tester"
    for entries in per_allocation.values():
        allocation, run = entries[0]
        n = len(entries)
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=actor_user_id,
            action="allocation.released",
            entity_type="test_allocation",
            entity_id=allocation.id,
            metadata={"user_id": str(user_id), "released": n, "why": why},
        )
        owner = db.execute(
            select(User).where(User.id == allocation.created_by)
        ).scalar_one_or_none()
        plural, were, are, them = (
            ("s", "were", "are", "them") if n != 1 else ("", "was", "is", "it")
        )
        if owner is not None and owner.is_active:
            notification_service.notify(
                db,
                tenant_id,
                actor_user_id,
                owner.id,
                owner.email,
                "allocation_released",
                "Allocated test cases need a new tester",
                f'{n} open test case{plural} in "{allocation.name}" {were} taken off {who} '
                f"({why}) and {are} unassigned. Assign {them} to someone else.",
                "test_run",
                run.id,
            )
    return len(rows)


def sweep_reminders(db: Session) -> int:
    """Run periodically by the worker. A tester is reminded once, per allocation, about the open
    test cases of active allocations that are due today or tomorrow (`due_soon`) and about those
    that are overdue (`overdue`); whoever allocated is also told about the overdue ones. A
    reminder is never sent twice for the same case (`test_allocation_reminders`); changing a due
    date or moving a case clears it. Archived projects and finished runs get none. Returns the
    notifications sent."""
    from app.core.db import set_tenant_context
    from app.models.tenant import Tenant

    sent = 0
    today = date.today()
    soon = today + timedelta(days=1)
    tenant_ids = db.execute(select(Tenant.id).where(Tenant.status == "approved")).scalars().all()
    for tenant_id in tenant_ids:
        set_tenant_context(db, str(tenant_id))
        rows = db.execute(
            select(
                TestRunCase.id,
                TestRunCase.assigned_to,
                TestRunCase.due_date,
                TestAllocation.id,
                TestAllocation.name,
                TestAllocation.created_by,
                TestAllocation.test_run_id,
            )
            .join(TestAllocationItem, TestAllocationItem.run_case_id == TestRunCase.id)
            .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
            .join(TestRun, TestRun.id == TestAllocation.test_run_id)
            .join(Project, Project.id == TestAllocation.project_id)
            .where(
                TestRunCase.tenant_id == tenant_id,
                TestRunCase.assigned_to.is_not(None),
                TestRunCase.status.in_(OPEN),
                TestRunCase.due_date.is_not(None),
                TestRunCase.due_date <= soon,
                TestAllocation.status == "active",
                TestRun.finished_at.is_(None),
                TestRun.paused_at.is_(None),
                Project.archived_at.is_(None),
            )
        ).all()
        if not rows:
            continue
        already = {
            (rc, kind)
            for rc, kind in db.execute(
                select(TestAllocationReminder.run_case_id, TestAllocationReminder.kind).where(
                    TestAllocationReminder.run_case_id.in_([r[0] for r in rows])
                )
            ).all()
        }
        fresh: dict[tuple[UUID, UUID, str], list[Any]] = {}  # (tester, allocation, kind)
        for r in rows:
            kind = "overdue" if r.due_date < today else "due_soon"
            if (r[0], kind) not in already:
                fresh.setdefault((r.assigned_to, r[3], kind), []).append(r)
        if not fresh:
            continue
        user_ids = {k[0] for k in fresh} | {v[0].created_by for v in fresh.values()}
        users = {
            u.id: u
            for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars()
            if u.is_active
        }
        overdue_by_allocation: dict[UUID, Counter[str]] = {}
        meta: dict[UUID, Any] = {}
        for (tester, allocation_id, kind), entries in fresh.items():
            first = entries[0]
            n = len(entries)
            plural, are, them = ("s", "are", "them") if n != 1 else ("", "is", "it")
            user = users.get(tester)
            if user is not None:
                if kind == "overdue":
                    title = "Allocated test cases are overdue"
                    body = (
                        f'{n} test case{plural} in "{first.name}" {are} past due. '
                        f"Please execute {them} or tell your manager."
                    )
                else:
                    when = "today" if min(e.due_date for e in entries) <= today else "tomorrow"
                    title = "Allocated test cases are due soon"
                    body = f'{n} test case{plural} in "{first.name}" {are} due {when}.'

                notification_service.notify(
                    db,
                    tenant_id,
                    None,
                    tester,
                    user.email,
                    "allocation_reminder",
                    title,
                    body,
                    "test_run",
                    first.test_run_id,
                )
                sent += 1
            if kind == "overdue":
                counter = overdue_by_allocation.setdefault(allocation_id, Counter())
                counter[user.name if user else "someone"] += n
                meta[allocation_id] = first
            for e in entries:
                db.add(TestAllocationReminder(tenant_id=tenant_id, run_case_id=e[0], kind=kind))
        for allocation_id, counter in overdue_by_allocation.items():
            first = meta[allocation_id]
            owner = users.get(first.created_by)
            if owner is None:
                continue
            total = sum(counter.values())
            detail = ", ".join(f"{name} {n}" for name, n in sorted(counter.items()))
            plural, are = ("s", "are") if total != 1 else ("", "is")
            notification_service.notify(
                db,
                tenant_id,
                None,
                owner.id,
                owner.email,
                "allocation_reminder",
                "Allocated test cases are overdue",
                f'{total} test case{plural} in "{first.name}" {are} overdue ({detail}).',
                "test_run",
                first.test_run_id,
            )
            sent += 1
        db.commit()
    return sent


def run_finished(db: Session, tenant_id: UUID, run_id: UUID, actor_user_id: UUID | None) -> None:
    """The allocation's test run finished (every case done, or finished by hand): the allocation
    is completed. The run's owner (the person who allocated) is already told by the run. In the
    caller's transaction, no commit."""
    allocation = db.execute(
        select(TestAllocation).where(
            TestAllocation.tenant_id == tenant_id, TestAllocation.test_run_id == run_id
        )
    ).scalar_one_or_none()
    if allocation is None or allocation.status != "active":
        return
    allocation.status = "completed"
    allocation.completed_at = datetime.now(UTC)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="allocation.completed",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={"test_run_id": str(run_id)},
    )


def run_reopened(db: Session, tenant_id: UUID, run_id: UUID, actor_user_id: UUID | None) -> None:
    """A finished run was reopened: a completed allocation is active again."""
    allocation = db.execute(
        select(TestAllocation).where(
            TestAllocation.tenant_id == tenant_id, TestAllocation.test_run_id == run_id
        )
    ).scalar_one_or_none()
    if allocation is None or allocation.status != "completed":
        return
    allocation.status = "active"
    allocation.completed_at = None
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="allocation.reopened",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={"test_run_id": str(run_id)},
    )


def cancel_group(db: Session, actor: Actor, group_id: UUID) -> GroupDetail:
    """Cancels every member that is still active (one transaction). A member whose run is
    already finished is left as it is."""
    if "allocation.create" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.create")
    group = _group(db, actor, group_id, lock=True)
    project = _project(db, actor, group.project_id, writable=True)
    execution_service._require_project_access(db, project, actor.role_code, actor.user_id)
    active = [m for m in _members(db, actor, group) if m.status == "active"]
    if not active:
        raise ConflictError("No allocation in this group is active")
    for member in active:
        run = execution_service._get_run_or_404(db, actor.tenant_id, member.test_run_id)
        if run.finished_at is None:
            _cancel_one(db, actor, member)
    gid = group.id
    db.commit()
    return get_group(db, actor, gid)
