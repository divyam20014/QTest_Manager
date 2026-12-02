"""ADR-176: what a tester does with allocated work (accept, decline, claim) and saved allocation
templates.

A tester has no `allocation.*` permission: they work on their own run cases, so these actions
are keyed by the run case and need only `testcase.execute` (and, for the project, the usual
membership). The manager's side (assign, reassign, cancel) is `allocation_service`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.core.audit import record_audit_event
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.models.allocation import (
    AllocationTemplate,
    TestAllocation,
    TestAllocationAssignment,
    TestAllocationItem,
    TestAllocationReminder,
)
from app.models.execution import TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.test_case import TestCase
from app.schemas.allocation import (
    AllocationCreate,
    AllocationDetail,
    ClaimableItem,
    DeclineRequest,
    ItemChange,
    TemplateBody,
    TemplateCreate,
    TemplateOut,
    TemplateUse,
)
from app.services import allocation_service as alloc
from app.services import notification_service
from app.services.allocation_service import OPEN, Actor

_ALL = {"include_repository": True, "include_deleted": True}


# --- one run case of an allocation ---------------------------------------------------------------


def _load(
    db: Session, actor: Actor, run_case_id: UUID
) -> tuple[TestAllocationItem, TestRunCase, TestAllocation, TestRun, Project]:
    """The allocation item behind a run case, with the run case locked for the change. 404 when
    it is not an allocated case or the caller cannot see its project."""
    row = db.execute(
        select(TestAllocationItem, TestRunCase, TestAllocation, TestRun, Project)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .join(TestRun, TestRun.id == TestAllocation.test_run_id)
        .join(Project, Project.id == TestAllocation.project_id)
        .where(TestAllocationItem.tenant_id == actor.tenant_id, TestRunCase.id == run_case_id)
        .with_for_update(of=TestRunCase)
        .execution_options(populate_existing=True)
    ).first()
    if row is None:
        raise NotFoundError("Allocated test case not found")
    item, run_case, allocation, run, project = row
    visible = alloc._visible_project_ids(db, actor)
    if visible is not None and project.id not in visible:
        raise NotFoundError("Allocated test case not found")
    return item, run_case, allocation, run, project


def _live(allocation: TestAllocation, run: TestRun, project: Project) -> None:
    if project.archived_at is not None:
        raise ConflictError("This project is archived, so it is read-only")
    if allocation.status != "active" or run.finished_at is not None:
        raise ConflictError("This allocation is no longer active")


def _change(allocation: TestAllocation, run_case: TestRunCase, accepted_at: Any) -> ItemChange:
    return ItemChange(
        run_case_id=run_case.id,
        allocation_id=allocation.id,
        allocation_name=allocation.name,
        assigned_to=run_case.assigned_to,
        accepted_at=accepted_at,
    )


def _mine(run_case: TestRunCase, actor: Actor) -> None:
    if run_case.assigned_to != actor.user_id:
        raise ForbiddenError("This test case is not assigned to you")


def accept(db: Session, actor: Actor, run_case_id: UUID) -> ItemChange:
    """The assignee confirms they will do it."""
    item, run_case, allocation, run, project = _load(db, actor, run_case_id)
    _live(allocation, run, project)
    _mine(run_case, actor)
    current = alloc._current_assignment(db, item.id)
    if current is None:
        raise ConflictError("This test case is not assigned to you")
    if current.accepted_at is None:
        current.accepted_at = datetime.now(UTC)
        record_audit_event(
            db,
            tenant_id=actor.tenant_id,
            user_id=actor.user_id,
            action="allocation.accepted",
            entity_type="test_allocation",
            entity_id=allocation.id,
            metadata={"run_case_id": str(run_case.id)},
        )
    accepted_at = current.accepted_at
    db.commit()
    return _change(allocation, run_case, accepted_at)


def decline(db: Session, actor: Actor, run_case_id: UUID, req: DeclineRequest) -> ItemChange:
    """The assignee gives an unstarted test case back, with a reason. It becomes unassigned and
    whoever allocated is told."""
    item, run_case, allocation, run, project = _load(db, actor, run_case_id)
    _live(allocation, run, project)
    _mine(run_case, actor)
    if run_case.status != "pending" or run_case.started_at is not None:
        raise ConflictError(
            "You have already started this test case; ask your manager to move it to someone else"
        )
    current = alloc._current_assignment(db, item.id)
    if current is not None:
        current.ended_at = datetime.now(UTC)
        current.end_reason = "declined"
        current.reason = req.reason
    run_case.assigned_to = None
    db.execute(
        delete(TestAllocationReminder).where(TestAllocationReminder.run_case_id == run_case.id)
    )
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.declined",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={"run_case_id": str(run_case.id), "reason": req.reason},
    )
    person = db.execute(select(User).where(User.id == actor.user_id)).scalar_one()
    owner = db.execute(select(User).where(User.id == allocation.created_by)).scalar_one_or_none()
    if owner is not None and owner.is_active:
        notification_service.notify(
            db,
            actor.tenant_id,
            actor.user_id,
            owner.id,
            owner.email,
            "allocation_released",
            "A tester declined an allocated test case",
            f'{person.name} declined a test case in "{allocation.name}": {req.reason}. '
            "It is unassigned.",
            "test_run",
            run.id,
        )
    db.commit()
    return _change(allocation, run_case, None)


# --- claiming ------------------------------------------------------------------------------------


def _held(db: Session, tenant_id: UUID, allocation_id: UUID, user_id: UUID) -> int:
    return db.execute(
        select(func.count(TestRunCase.id))
        .join(TestAllocationItem, TestAllocationItem.run_case_id == TestRunCase.id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestAllocationItem.allocation_id == allocation_id,
            TestRunCase.assigned_to == user_id,
            TestRunCase.status.in_(OPEN),
        )
    ).scalar_one()


def claim(db: Session, actor: Actor, run_case_id: UUID) -> ItemChange:
    """A tester takes an unassigned test case of an allocation that allows claiming. Checked on
    the server under a lock on the run case, so two testers cannot claim the same one."""
    item, run_case, allocation, run, project = _load(db, actor, run_case_id)
    _live(allocation, run, project)
    if not allocation.allow_claim:
        raise ForbiddenError("Test cases of this allocation cannot be claimed")
    if run_case.assigned_to is not None:
        raise ConflictError("Someone already has this test case")
    if run_case.status not in OPEN or run_case.started_at is not None:
        raise ConflictError("This test case can no longer be claimed")
    user = db.execute(select(User).where(User.id == actor.user_id)).scalar_one()
    if not user.is_active:
        raise ForbiddenError("The account is not active")
    # a member of the project who may execute tests there (the same rule as an assignment)
    alloc._validate_testers(db, actor.tenant_id, project, [user.id])
    cap = allocation.claim_cap
    if cap is not None and _held(db, actor.tenant_id, allocation.id, user.id) >= cap:
        raise ConflictError(
            f"You already hold {cap} open test case{'s' if cap != 1 else ''} of this allocation; "
            "finish some before claiming more"
        )
    found = alloc._open_duplicates(db, actor.tenant_id, project.id, {(user.id, item.repo_case_id)})
    if found:
        raise ConflictError(
            f"You already have this test case open in '{next(iter(found.values()))}'"
        )
    now = datetime.now(UTC)
    run_case.assigned_to = user.id
    db.add(
        TestAllocationAssignment(
            tenant_id=actor.tenant_id,
            allocation_item_id=item.id,
            assignee_id=user.id,
            assigned_by=user.id,
            accepted_at=now,  # claiming it is accepting it
            reason="claimed by the tester",
        )
    )
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.claimed",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={"run_case_id": str(run_case.id)},
    )
    db.commit()
    return _change(allocation, run_case, now)


def claimable(db: Session, actor: Actor) -> list[ClaimableItem]:
    """The unassigned, unstarted test cases the caller may claim: allocations that allow it, in
    projects they work in and may execute in, whose cap they have not reached."""
    visible = alloc._visible_project_ids(db, actor)
    repo = aliased(TestCase)
    stmt = (
        select(TestAllocationItem, TestRunCase, TestAllocation, Project, repo)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .join(TestAllocation, TestAllocation.id == TestAllocationItem.allocation_id)
        .join(TestRun, TestRun.id == TestAllocation.test_run_id)
        .join(Project, Project.id == TestAllocation.project_id)
        .join(repo, repo.id == TestAllocationItem.repo_case_id)
        .where(
            TestAllocationItem.tenant_id == actor.tenant_id,
            TestAllocation.allow_claim.is_(True),
            TestAllocation.status == "active",
            TestRun.finished_at.is_(None),
            Project.archived_at.is_(None),
            TestRunCase.assigned_to.is_(None),
            TestRunCase.status == "pending",
            TestRunCase.started_at.is_(None),
        )
        .order_by(TestAllocation.created_at.desc(), repo.display_seq)
        .limit(500)
        .execution_options(**_ALL)
    )
    if visible is not None:
        stmt = stmt.where(TestAllocation.project_id.in_(visible or {UUID(int=0)}))
    rows = db.execute(stmt).all()
    user = db.execute(select(User).where(User.id == actor.user_id)).scalar_one()
    may: dict[UUID, bool] = {}
    held: dict[UUID, int] = {}
    out: list[ClaimableItem] = []
    for _item, run_case, allocation, project, repo_case in rows:
        if project.id not in may:
            may[project.id] = alloc.is_assigned(db, project, user.id) and alloc._can_execute(
                db, actor.tenant_id, project, user
            )
        if not may[project.id]:
            continue
        if allocation.id not in held:
            held[allocation.id] = _held(db, actor.tenant_id, allocation.id, user.id)
        cap = allocation.claim_cap
        if cap is not None and held[allocation.id] >= cap:
            continue
        out.append(
            ClaimableItem(
                run_case_id=run_case.id,
                allocation_id=allocation.id,
                allocation_name=allocation.name,
                project_id=project.id,
                project_name=project.name,
                priority=allocation.priority,
                due_date=run_case.due_date,
                repo_display_id=repo_case.display_id,
                title=repo_case.title,
                held=held[allocation.id],
                claim_cap=cap,
            )
        )
    return out


# --- templates -----------------------------------------------------------------------------------


def _template_out(t: AllocationTemplate, names: dict[UUID, str]) -> TemplateOut:
    return TemplateOut(
        id=t.id,
        name=t.name,
        description=t.description,
        body=TemplateBody.model_validate(t.body),
        created_by=t.created_by,
        created_by_name=names.get(t.created_by),
        created_at=t.created_at,
    )


def _names(db: Session, templates: list[AllocationTemplate]) -> dict[UUID, str]:
    ids = {t.created_by for t in templates}
    if not ids:
        return {}
    return {u.id: u.name for u in db.execute(select(User).where(User.id.in_(ids))).scalars()}


def _require_create(actor: Actor) -> None:
    if "allocation.create" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.create")


def list_templates(db: Session, actor: Actor) -> list[TemplateOut]:
    rows = list(
        db.execute(
            select(AllocationTemplate)
            .where(AllocationTemplate.tenant_id == actor.tenant_id)
            .order_by(func.lower(AllocationTemplate.name))
        ).scalars()
    )
    names = _names(db, rows)
    return [_template_out(t, names) for t in rows]


def create_template(db: Session, actor: Actor, req: TemplateCreate) -> TemplateOut:
    _require_create(actor)
    taken = db.execute(
        select(AllocationTemplate.id).where(
            AllocationTemplate.tenant_id == actor.tenant_id,
            func.lower(AllocationTemplate.name) == req.name.lower(),
        )
    ).first()
    if taken is not None:
        raise ConflictError(f"A template called '{req.name}' already exists")
    row = AllocationTemplate(
        tenant_id=actor.tenant_id,
        name=req.name,
        description=req.description,
        body=req.body.model_dump(mode="json"),
        created_by=actor.user_id,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError(f"A template called '{req.name}' already exists") from None
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation_template.created",
        entity_type="allocation_template",
        entity_id=row.id,
        metadata={"name": req.name},
    )
    db.commit()
    out = _template_out(row, _names(db, [row]))
    return out


def _get_template(db: Session, actor: Actor, template_id: UUID) -> AllocationTemplate:
    row = db.execute(
        select(AllocationTemplate).where(
            AllocationTemplate.tenant_id == actor.tenant_id, AllocationTemplate.id == template_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Template not found")
    return row


def delete_template(db: Session, actor: Actor, template_id: UUID) -> None:
    _require_create(actor)
    row = _get_template(db, actor, template_id)
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation_template.deleted",
        entity_type="allocation_template",
        entity_id=row.id,
        metadata={"name": row.name},
    )
    db.delete(row)
    db.commit()


def use_template(
    db: Session, actor: Actor, template_id: UUID, req: TemplateUse
) -> AllocationDetail:
    """Allocates the template again: its test cases and plan, with this name and these dates.
    Everything is validated as for any allocation (the suites may have changed, testers may
    have left)."""
    _require_create(actor)
    row = _get_template(db, actor, template_id)
    body = dict(row.body)
    project_id = req.project_id or body.get("project_id")
    if project_id is None:
        raise ValidationAppError("Choose the project", fields={"project_id": "required"})
    body.update(
        project_id=project_id,
        name=req.name,
        start_date=req.start_date,
        due_date=req.due_date,
    )
    if req.assignment is not None:
        body["assignment"] = req.assignment.model_dump(mode="json")
    if req.duplicates is not None:
        body["duplicates"] = req.duplicates
    return alloc.allocate(db, actor, AllocationCreate.model_validate(body))
