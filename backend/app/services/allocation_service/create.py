"""Previewing and creating an allocation."""

from __future__ import annotations

from collections import Counter
from datetime import date
from uuid import UUID

from sqlalchemy import select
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
    TestAllocationGroup,
    TestAllocationItem,
)
from app.models.execution import TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.test_case import TestCase, TestCaseVersion
from app.schemas.allocation import (
    AllocationCreate,
    AllocationDetail,
    AllocationPreview,
    TesterLoad,
)
from app.services import (
    execution_service,
    run_context,
)
from app.services import test_case_service as tcs
from app.services.allocation_service.common import (
    Actor,
    _Created,
    _project,
    _Source,
    _Stats,
    _validate_testers,
)
from app.services.allocation_service.planning import (
    _distribute,
    _duplicate_message,
    _notify_assignments,
    _open_counts,
    _open_duplicates,
    _plan_testers,
    _tester_loads,
    _workload_warnings,
)
from app.services.allocation_service.read import (
    get_allocation,
)
from app.services.allocation_service.sources import (
    _copy_into_project,
    _estimate_copies,
    _load_repo_cases,
    _resolve_sources,
)

MAX_FAN_OUT = 10000  # testers x test cases in one 'each' allocation


def _create(db: Session, actor: Actor, req: AllocationCreate, *, dry_run: bool = False) -> _Created:
    if "allocation.create" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.create")
    wants_assign = req.assignment.strategy != "none"
    if wants_assign and "allocation.assign" not in actor.permissions:
        raise ForbiddenError("Missing permission: allocation.assign")
    project = _project(db, actor, req.project_id, writable=True)
    execution_service._require_project_access(db, project, actor.role_code, actor.user_id)
    if req.due_date and req.due_date < date.today():
        raise ValidationAppError("The due date is in the past", fields={"due_date": "past"})

    stats = _Stats()
    sources = _resolve_sources(db, actor.tenant_id, req, stats)
    cases = _load_repo_cases(db, actor.tenant_id, sources, req.skip_unavailable, stats)
    testers = _plan_testers(req.assignment)
    users = _validate_testers(db, actor.tenant_id, project, testers)
    repo_ids = [c.id for _, c in cases]
    unknown_manual = [k for k in req.assignment.manual if k not in set(repo_ids)]
    if unknown_manual:
        raise ValidationAppError(
            f"{len(unknown_manual)} test case(s) in the manual assignment are not being allocated",
            fields={"assignment": "unknown case"},
        )
    before = _open_counts(db, actor.tenant_id, testers)
    fan_out = req.assignment.strategy == "each"
    if fan_out:
        if len(testers) * len(repo_ids) > MAX_FAN_OUT:
            raise ValidationAppError(
                f"{len(testers)} testers x {len(repo_ids)} test cases is more than {MAX_FAN_OUT} "
                "executions at once; give it to fewer testers or in smaller parts",
                fields={"assignment": "too large"},
            )
        # every tester gets every case: one mapping (and one allocation) per tester
        mappings: list[tuple[UUID | None, dict[UUID, UUID | None]]] = [
            (t, {c: t for c in repo_ids}) for t in testers
        ]
    else:
        mappings = [(None, _distribute(req.assignment, repo_ids, before))]

    # A tester is not given what they already hold open in this project (ADR-174).
    labels = {c.id: c.display_id or str(c.id) for _, c in cases}
    pairs = {(t, c) for _tester, m in mappings for c, t in m.items() if t is not None}
    found = _open_duplicates(db, actor.tenant_id, project.id, pairs)
    if found and req.duplicates == "block":
        raise ConflictError(
            f"{len(found)} assignment(s) would duplicate open work: "
            f"{_duplicate_message(found, users, labels)}. Leave those out, or allow the duplicates."
        )
    if found and req.duplicates == "skip":
        if fan_out:
            mappings = [
                (t, {c: u for c, u in m.items() if (u, c) not in found}) for t, m in mappings
            ]
            mappings = [(t, m) for t, m in mappings if m]
            if not mappings:
                raise ValidationAppError(
                    "Nothing to allocate: every chosen tester already has these test cases open"
                )
        else:
            mappings = [
                (t, {c: (None if (u, c) in found else u) for c, u in m.items()})
                for t, m in mappings
            ]
        stats.warnings.append(
            f"{len(found)} assignment(s) were left out because the tester already has that test "
            "case open."
        )
    elif found:
        stats.warnings.append(
            f"{len(found)} assignment(s) duplicate open work the tester already has."
        )

    if fan_out:
        loads = [
            TesterLoad(
                user_id=t,  # type: ignore[arg-type]
                name=users[t].name,  # type: ignore[index]
                given=len(m),
                open_before=before.get(t, 0),  # type: ignore[arg-type]
                open_after=before.get(t, 0) + len(m),  # type: ignore[arg-type]
            )
            for t, m in mappings
        ]
        unassigned = 0
    else:
        mapping = mappings[0][1]
        loads = _tester_loads(mapping, before, users)
        unassigned = sum(1 for v in mapping.values() if v is None)
    stats.warnings.extend(_workload_warnings(loads))
    if wants_assign and unassigned:
        stats.warnings.append(f"{unassigned} test case(s) were left without a tester.")

    if dry_run:
        # A preview only reports; it writes nothing and does no per-case work.
        _estimate_copies(db, actor, project, [c for _s, c in cases], stats)
        items = sum(len(m) for _t, m in mappings)  # one item per case in each allocation
        return _Created([], None, [], stats, loads, unassigned, items, len(mappings))

    # the project's copies (made once, shared by every tester's allocation)
    module_cache: dict[tuple[str, ...], UUID | None] = {}
    copies: list[tuple[_Source, TestCase, TestCase, TestCaseVersion]] = []
    for source, repo_case in cases:
        project_case, _copy_version = _copy_into_project(
            db, actor, project, repo_case, module_cache, stats
        )
        copies.append((source, repo_case, project_case, tcs._get_current_version(db, repo_case)))

    group: TestAllocationGroup | None = None
    if fan_out:
        group = TestAllocationGroup(
            tenant_id=actor.tenant_id,
            project_id=project.id,
            name=req.name,
            created_by=actor.user_id,
        )
        db.add(group)
        db.flush()
    allocations: list[TestAllocation] = []
    items: list[TestAllocationItem] = []
    for tester, mapping in mappings:
        name = req.name if tester is None else f"{req.name[:100]} - {users[tester].name}"[:120]
        allocation, made = _make_allocation(
            db, actor, req, project, name, copies, mapping, users, testers, stats, group
        )
        allocations.append(allocation)
        items.extend(made)
    return _Created(
        allocations, group, items, stats, loads, unassigned, len(items), len(allocations)
    )


def _make_allocation(
    db: Session,
    actor: Actor,
    req: AllocationCreate,
    project: Project,
    name: str,
    copies: list[tuple[_Source, TestCase, TestCase, TestCaseVersion]],
    mapping: dict[UUID, UUID | None],
    users: dict[UUID, User],
    testers: list[UUID],
    stats: _Stats,
    group: TestAllocationGroup | None,
) -> tuple[TestAllocation, list[TestAllocationItem]]:
    """One allocation: its test run over the project's copies, the items, who has what. Only the
    cases in `mapping` are in it (a tester's share can be smaller than the whole set)."""
    copies = [c for c in copies if c[1].id in mapping]
    run = execution_service.build_run(
        db,
        actor.tenant_id,
        actor.user_id,
        project.id,
        name=name,
        run_type=req.run_type,
        cases=[project_case for _s, _r, project_case, _v in copies],
        due_date=req.due_date,
        run_context_ids=run_context.RunContext(req.environment_id, req.build_id, req.release_id),
        audit_extra={"source": "allocation"},
    )
    run_cases = {
        rc.test_case_id: rc
        for rc in db.execute(select(TestRunCase).where(TestRunCase.test_run_id == run.id)).scalars()
    }
    allocation = TestAllocation(
        tenant_id=actor.tenant_id,
        project_id=project.id,
        name=name,
        priority=req.priority,
        start_date=req.start_date,
        due_date=req.due_date,
        note=req.note,
        test_run_id=run.id,
        created_by=actor.user_id,
        group_id=group.id if group else None,
        allow_claim=req.allow_claim,
        claim_cap=req.claim_cap,
    )
    db.add(allocation)
    db.flush()
    items: list[TestAllocationItem] = []
    for source, repo_case, project_case, repo_version in copies:
        run_case = run_cases[project_case.id]
        item = TestAllocationItem(
            tenant_id=actor.tenant_id,
            allocation_id=allocation.id,
            repo_case_id=repo_case.id,
            repo_case_version_id=repo_version.id,
            repo_case_version=repo_version.version_number,
            suite_id=source.suite_id,
            suite_version=source.suite_version,
            project_case_id=project_case.id,
            run_case_id=run_case.id,
        )
        db.add(item)
        db.flush()
        items.append(item)
        tester = mapping.get(repo_case.id)
        if tester is not None:
            run_case.assigned_to = tester
            db.add(
                TestAllocationAssignment(
                    tenant_id=actor.tenant_id,
                    allocation_item_id=item.id,
                    assignee_id=tester,
                    assigned_by=actor.user_id,
                )
            )
    _notify_assignments(
        db,
        actor,
        users,
        Counter(u for u in mapping.values() if u is not None),
        run,
        name,
        req.due_date,
    )
    record_audit_event(
        db,
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        action="allocation.created",
        entity_type="test_allocation",
        entity_id=allocation.id,
        metadata={
            "name": name,
            "project_id": str(project.id),
            "test_run_id": str(run.id),
            "case_count": len(items),
            "suites": [str(s.suite_id) for s in req.suites],
            "scopes": [f"{s.level}:{s.id}" for s in req.scopes],
            "strategy": req.assignment.strategy,
            "testers": [str(t) for t in testers],
            "excluded": len(stats.excluded),
            "copies_created": stats.created,
            "copies_refreshed": stats.refreshed,
            **({"group_id": str(group.id)} if group else {}),
        },
    )
    return allocation, items


def preview(db: Session, actor: Actor, req: AllocationCreate) -> AllocationPreview:
    """The same work as `allocate`, rolled back."""
    try:
        made = _create(db, actor, req, dry_run=True)
        result = AllocationPreview(
            case_count=made.case_count,
            excluded=made.stats.excluded,
            copies_to_create=made.stats.created,
            copies_to_refresh=made.stats.refreshed,
            copies_reused=made.stats.reused,
            modules_to_create=made.stats.modules,
            testers=made.loads,
            unassigned=made.unassigned,
            warnings=made.stats.warnings,
            allocations=made.allocation_count,
        )
    finally:
        db.rollback()
    return result


def allocate(db: Session, actor: Actor, req: AllocationCreate) -> AllocationDetail:
    """One allocation; for strategy `each`, the first tester's, with `group_id` and `group_size`
    saying the rest are in the group."""
    try:
        made = _create(db, actor, req)
        db.commit()
    except Exception:
        db.rollback()
        raise
    detail = get_allocation(db, actor, made.allocations[0].id)
    detail.excluded = made.stats.excluded
    detail.copies_created = made.stats.created
    detail.copies_refreshed = made.stats.refreshed
    detail.warnings = made.stats.warnings
    detail.group_size = len(made.allocations)
    return detail
