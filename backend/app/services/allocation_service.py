"""ADR-168: allocate repository test cases and suites to a project and its testers.

Master data and execution stay apart. A repository case is never executed. Allocating it gives
the project **its own copy** (a project test case that remembers the repository case and the
version it came from, approved because the repository version is), and the allocation owns one
**test run** in the project whose run cases pin that copy's version, exactly like any run. So
execution, results, evidence, defects and retests are the existing ones; this module adds who
was given what (items and assignment history), the priority and dates, and the workload view.

Everything an allocation writes (copies, modules, the run, items, assignments, notifications,
the audit event) is one transaction. `preview` runs the same code and rolls it back, so what the
wizard shows is what would happen.

Validated on the server, never by the screen: the project exists in this organization, is not
archived, and the caller may work in it; every tester is an active member (or the owner) of the
project and may execute tests there; every repository case is live and approved.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import cycle
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, aliased

from app.core.audit import record_audit_event
from app.core.auth import _load_role_and_permissions
from app.core.concurrency import bump_row_version
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.project_access import access_for_project, tier_of
from app.models.allocation import (
    TestAllocation,
    TestAllocationAssignment,
    TestAllocationGroup,
    TestAllocationItem,
    TestAllocationReminder,
)
from app.models.execution import TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project, ProjectMember
from app.models.repository_suite import RepoSuite
from app.models.test_case import TestCase, TestCaseVersion
from app.models.test_module import TestModule
from app.schemas.allocation import (
    AllocationCreate,
    AllocationDetail,
    AllocationList,
    AllocationPreview,
    AllocationSummary,
    AllocationUpdate,
    AssignmentPlan,
    AssignRequest,
    ChangeResult,
    GroupDetail,
    HistoryEntry,
    ItemOut,
    Problem,
    Progress,
    ReassignRequest,
    ScopeSelection,
    TesterLoad,
    TesterOut,
    WorkloadOut,
    WorkloadRow,
)
from app.schemas.test_case import StepIn
from app.services import (
    display_id_service,
    execution_service,
    notification_service,
    run_context,
)
from app.services import repository_suite_service as suites
from app.services import test_case_service as tcs
from app.services.project_service import is_assigned

MAX_FAN_OUT = 10000  # testers x test cases in one 'each' allocation
_CHUNK = 5000  # ids per IN (...) read
WARN_OVER = 40  # open cases per tester above which an allocation warns
OPEN = ("pending", "in_progress", "blocked")
DONE = ("passed", "failed", "ignored")
DEFAULT_PAGE_SIZE = 25
_ALL = {"include_repository": True, "include_deleted": True}


@dataclass(frozen=True)
class Actor:
    tenant_id: UUID
    user_id: UUID
    role_code: str
    permissions: frozenset[str]


@dataclass
class _Source:
    case_id: UUID
    suite_id: UUID | None = None
    suite_version: int | None = None


@dataclass
class _Created:
    allocations: list[TestAllocation]
    group: TestAllocationGroup | None
    items: list[TestAllocationItem]
    stats: _Stats
    loads: list[TesterLoad]
    unassigned: int
    case_count: int = 0
    allocation_count: int = 0


@dataclass
class _Stats:
    created: int = 0
    refreshed: int = 0
    reused: int = 0
    modules: int = 0
    excluded: list[Problem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# --- access --------------------------------------------------------------------------------------


def _visible_project_ids(db: Session, actor: Actor) -> set[UUID] | None:
    """None = every project of the organization (Admin, or `project.view.all`)."""
    if actor.role_code == "admin" or "project.view.all" in actor.permissions:
        return None
    rows = db.execute(
        select(ProjectMember.project_id).where(ProjectMember.user_id == actor.user_id)
    ).scalars()
    owned = db.execute(
        select(Project.id).where(
            Project.tenant_id == actor.tenant_id, Project.owner_id == actor.user_id
        )
    ).scalars()
    return {*rows, *owned}


def _project(db: Session, actor: Actor, project_id: UUID, *, writable: bool) -> Project:
    project = db.execute(
        select(Project).where(Project.tenant_id == actor.tenant_id, Project.id == project_id)
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found")
    visible = _visible_project_ids(db, actor)
    if visible is not None and project.id not in visible:
        raise ForbiddenError("You are not assigned to this project")
    if writable and project.archived_at is not None:
        raise ConflictError("This project is archived, so it is read-only")
    return project


def _can_execute(db: Session, tenant_id: UUID, project: Project, user: User) -> bool:
    try:
        role_code, _display, perms = _load_role_and_permissions(db, tenant_id, user.id)
    except UnauthorizedError:
        return False
    _tier, project_perms = access_for_project(
        db, user.id, tier_of(role_code, perms), perms, project.id
    )
    return "testcase.execute" in project_perms


def _validate_testers(
    db: Session, tenant_id: UUID, project: Project, ids: list[UUID]
) -> dict[UUID, User]:
    """Every tester is an active user of this organization, a member (or the owner) of the
    project, and may execute tests in it."""
    if not ids:
        return {}
    users = {
        u.id: u
        for u in db.execute(
            select(User).where(User.tenant_id == tenant_id, User.id.in_(ids))
        ).scalars()
    }
    problems: list[str] = []
    for uid in ids:
        user = users.get(uid)
        if user is None:
            problems.append(f"{uid}: no such user")
        elif not user.is_active:
            problems.append(f"{user.name}: the account is not active")
        elif not is_assigned(db, project, uid):
            problems.append(f"{user.name}: not a member of this project")
        elif not _can_execute(db, tenant_id, project, user):
            problems.append(f"{user.name}: cannot execute tests in this project")
    if problems:
        raise ValidationAppError(
            "These testers cannot be given test cases: " + "; ".join(problems),
            fields={"assignee_ids": "invalid"},
        )
    return users


# --- sources -------------------------------------------------------------------------------------


def _resolve_sources(
    db: Session, tenant_id: UUID, req: AllocationCreate, stats: _Stats
) -> list[_Source]:
    ordered: list[_Source] = []
    seen: set[UUID] = set()
    for selection in req.suites:
        suite = db.execute(
            select(RepoSuite).where(
                RepoSuite.tenant_id == tenant_id, RepoSuite.id == selection.suite_id
            )
        ).scalar_one_or_none()
        if suite is None:
            raise NotFoundError("Test suite not found")
        if suite.archived_at is not None:
            raise ConflictError(f"The test suite '{suite.name}' is archived")
        members = suites.current_case_ids(db, tenant_id, suite)
        wanted = members
        if selection.test_case_ids is not None:
            outside = [c for c in selection.test_case_ids if c not in set(members)]
            if outside:
                raise ValidationAppError(
                    f"{len(outside)} test case(s) are not in the current version of the suite "
                    f"'{suite.name}'",
                    fields={"suites": "not in suite"},
                )
            chosen = set(selection.test_case_ids)
            wanted = [c for c in members if c in chosen]  # the suite's own order
        for case_id in wanted:
            if case_id not in seen:
                seen.add(case_id)
                ordered.append(_Source(case_id, suite.id, suite.current_version))
    for scope in req.scopes:
        for case_id in _scope_case_ids(db, tenant_id, scope):
            if case_id not in seen:
                seen.add(case_id)
                ordered.append(_Source(case_id))
    for case_id in req.test_case_ids:
        if case_id not in seen:
            seen.add(case_id)
            ordered.append(_Source(case_id))
    return ordered


def _scope_case_ids(db: Session, tenant_id: UUID, scope: ScopeSelection) -> list[UUID]:
    """The approved, live repository cases in a domain, product or module (sub-nodes included),
    in id order. Drafts and archived cases are not part of a whole-scope allocation."""
    from app.models.repository import RepoDomain, RepoModule, RepoProduct
    from app.services import repository_service as repo

    model, column = {
        "domain": (RepoDomain, TestCase.repo_domain_id),
        "product": (RepoProduct, TestCase.repo_product_id),
        "module": (RepoModule, TestCase.repo_module_id),
    }[scope.level]
    node = db.execute(
        select(model).where(model.tenant_id == tenant_id, model.id == scope.id)
    ).scalar_one_or_none()
    if node is None or getattr(node, "deleted_at", None) is not None:
        raise NotFoundError(f"The {scope.level} was not found")
    ids = (
        [scope.id]
        if scope.level == "domain"
        else repo._descendant_ids(db, model, tenant_id, scope.id)
    )
    rows = db.execute(
        select(TestCase.id)
        .where(
            TestCase.tenant_id == tenant_id,
            TestCase.scope == "repository",
            column.in_(ids),
            TestCase.status == "approved",
            TestCase.archived_at.is_(None),
        )
        .order_by(TestCase.display_seq, TestCase.id)
        .execution_options(include_repository=True)
    ).scalars()
    return list(rows)


def _load_repo_cases(
    db: Session, tenant_id: UUID, sources: list[_Source], skip: bool, stats: _Stats
) -> list[tuple[_Source, TestCase]]:
    infos = suites._case_infos(db, tenant_id, [s.case_id for s in sources])
    unknown = [str(s.case_id) for s in sources if s.case_id not in infos]
    if unknown:
        # Not a repository test case of this organization at all: a malformed request, never
        # something to skip over.
        raise ValidationAppError(
            f"{len(unknown)} id(s) are not repository test cases of this organization: "
            + ", ".join(unknown[:5]),
            fields={"test_case_ids": "unknown"},
        )
    ok: list[tuple[_Source, TestCase]] = []
    bad: list[Problem] = []
    for source in sources:
        case = infos.get(source.case_id)
        problem = suites.case_problem(case)
        if problem is None:
            ok.append((source, case))  # type: ignore[arg-type]
        else:
            bad.append(
                Problem(
                    test_case_id=source.case_id,
                    display_id=case.display_id if case else None,
                    message=problem,
                )
            )
    if bad and not skip:
        listed = "; ".join(f"{b.display_id or b.test_case_id}: {b.message}" for b in bad[:10])
        raise ConflictError(
            f"{len(bad)} test case(s) cannot be allocated: {listed}. Only approved, live "
            "repository test cases can be allocated."
        )
    stats.excluded = bad
    if not ok:
        raise ValidationAppError("There are no test cases to allocate")
    return ok


# --- the project's copy of a repository case -----------------------------------------------------


def _repo_path(db: Session, tenant_id: UUID, case: TestCase) -> list[str]:
    """Product chain then module chain of a repository case: the names of the project modules
    its copy goes under."""
    from app.models.repository import RepoModule, RepoProduct

    def chain(model: Any, node_id: UUID | None) -> list[str]:
        names: list[str] = []
        seen: set[UUID] = set()
        while node_id is not None and node_id not in seen:
            seen.add(node_id)
            node = db.execute(
                select(model).where(model.tenant_id == tenant_id, model.id == node_id)
            ).scalar_one_or_none()
            if node is None:
                break
            names.append(node.name)
            node_id = node.parent_id
        return list(reversed(names))

    return chain(RepoProduct, case.repo_product_id) + chain(RepoModule, case.repo_module_id)


def _project_module(
    db: Session,
    tenant_id: UUID,
    project: Project,
    names: list[str],
    cache: dict[tuple[str, ...], UUID | None],
    stats: _Stats,
) -> UUID | None:
    if not names:
        return None
    key = tuple(names)
    if key in cache:
        return cache[key]
    parent_id: UUID | None = None
    for depth in range(len(names)):
        prefix = tuple(names[: depth + 1])
        if prefix in cache and cache[prefix] is not None:
            parent_id = cache[prefix]
            continue
        found = db.execute(
            select(TestModule).where(
                TestModule.tenant_id == tenant_id,
                TestModule.project_id == project.id,
                TestModule.name == names[depth],
                TestModule.parent_id == parent_id if parent_id else TestModule.parent_id.is_(None),
            )
        ).scalar_one_or_none()
        if found is None:
            found = TestModule(
                tenant_id=tenant_id, project_id=project.id, parent_id=parent_id, name=names[depth]
            )
            db.add(found)
            db.flush()
            stats.modules += 1
        cache[prefix] = found.id
        parent_id = found.id
    return parent_id


def _copy_into_project(
    db: Session,
    actor: Actor,
    project: Project,
    repo_case: TestCase,
    module_cache: dict[tuple[str, ...], UUID | None],
    stats: _Stats,
) -> tuple[TestCase, TestCaseVersion]:
    """The project's own copy of a repository case, at the repository's current (approved)
    version: reused when it is already that version, refreshed (a new version of the copy)
    when the repository moved on, created when there is none."""
    version = tcs._get_current_version(db, repo_case)
    steps = [
        StepIn(action=s.action, expected=s.expected, test_data=s.test_data)
        for s in tcs._steps_for_version(db, version.id)
    ]
    existing = db.execute(
        select(TestCase).where(
            TestCase.tenant_id == actor.tenant_id,
            TestCase.project_id == project.id,
            TestCase.source_repo_case_id == repo_case.id,
        )
    ).scalar_one_or_none()

    def fill(case: TestCase) -> None:
        case.title = repo_case.title
        case.priority = repo_case.priority
        case.test_type = repo_case.test_type
        case.severity = repo_case.severity
        case.automation_status = repo_case.automation_status
        case.environment = repo_case.environment
        case.requirement_ref = repo_case.requirement_ref

    def write(case: TestCase) -> TestCaseVersion:
        new_version = tcs._write_version(
            db,
            actor.tenant_id,
            case,
            repo_case.title,
            version.description,
            steps,
            actor.user_id,
            version.scenario_id,
            version.scenario_description,
            version.prerequisite,
            version.test_data,
            version.postconditions,
            version.expected_result,
        )
        new_version.approved_by = version.approved_by or actor.user_id
        new_version.approved_at = version.approved_at or datetime.now(UTC)
        case.source_repo_version = version.version_number
        case.status = "approved"
        return new_version

    if existing is None:
        module_id = _project_module(
            db,
            actor.tenant_id,
            project,
            _repo_path(db, actor.tenant_id, repo_case),
            module_cache,
            stats,
        )
        seq, display_id = display_id_service.next_display_id(db, actor.tenant_id, "test_case")
        case = TestCase(
            tenant_id=actor.tenant_id,
            project_id=project.id,
            scope="project",
            title=repo_case.title,
            priority=repo_case.priority,
            status="approved",
            created_by=actor.user_id,
            display_seq=seq,
            display_id=display_id,
            module_id=module_id,
            source_repo_case_id=repo_case.id,
            source_repo_version=version.version_number,
        )
        fill(case)
        db.add(case)
        db.flush()
        stats.created += 1
        return case, write(case)

    if existing.status == "deprecated":
        raise ConflictError(
            f"The project's copy {existing.display_id} of {repo_case.display_id} is deprecated"
        )
    if existing.source_repo_version == version.version_number:
        if existing.status != "approved":
            raise ConflictError(
                f"The project's copy {existing.display_id} of {repo_case.display_id} was changed "
                f"in the project and is {existing.status.replace('_', ' ')}; approve it there first"
            )
        stats.reused += 1
        return existing, tcs._get_current_version(db, existing)
    # The repository has a newer approved version: the copy gets it as a new version, so runs
    # that used the old one keep their pinned text.
    fill(existing)
    new_version = write(existing)
    bump_row_version(existing)
    stats.refreshed += 1
    return existing, new_version


def _estimate_copies(
    db: Session, actor: Actor, project: Project, repo_cases: list[TestCase], stats: _Stats
) -> None:
    """What `_copy_into_project` would do for these cases, worked out with a few set-based reads
    and no writes: how many project copies are created, refreshed or reused, how many project
    modules are made, and the same conflicts it would raise."""
    from app.models.repository import RepoModule, RepoProduct

    tenant_id = actor.tenant_id
    versions: dict[UUID, int] = {}
    version_ids = [c.current_version_id for c in repo_cases]
    for i in range(0, len(version_ids), _CHUNK):
        versions.update(
            db.execute(
                select(TestCaseVersion.id, TestCaseVersion.version_number).where(
                    TestCaseVersion.id.in_(version_ids[i : i + _CHUNK])
                )
            ).all()
        )
    existing: dict[UUID, TestCase] = {}
    case_ids = [c.id for c in repo_cases]
    for i in range(0, len(case_ids), _CHUNK):
        for copy in db.execute(
            select(TestCase).where(
                TestCase.tenant_id == tenant_id,
                TestCase.project_id == project.id,
                TestCase.source_repo_case_id.in_(case_ids[i : i + _CHUNK]),
            )
        ).scalars():
            existing[copy.source_repo_case_id] = copy  # type: ignore[index]

    new_cases: list[TestCase] = []
    for repo_case in repo_cases:
        number = versions[repo_case.current_version_id]  # type: ignore[index]
        copy = existing.get(repo_case.id)
        if copy is None:
            new_cases.append(repo_case)
        elif copy.status == "deprecated":
            raise ConflictError(
                f"The project's copy {copy.display_id} of {repo_case.display_id} is deprecated"
            )
        elif copy.source_repo_version == number:
            if copy.status != "approved":
                raise ConflictError(
                    f"The project's copy {copy.display_id} of {repo_case.display_id} was changed "
                    f"in the project and is {copy.status.replace('_', ' ')}; approve it there first"
                )
            stats.reused += 1
        else:
            stats.refreshed += 1
    stats.created += len(new_cases)
    if not new_cases:
        return

    def tree(model: Any) -> dict[UUID, tuple[str, UUID | None]]:
        rows = db.execute(
            select(model.id, model.name, model.parent_id).where(model.tenant_id == tenant_id)
        ).all()
        return {r[0]: (r[1], r[2]) for r in rows}

    nodes = {"product": tree(RepoProduct), "module": tree(RepoModule)}

    def chain(kind: str, node_id: UUID | None) -> list[str]:
        names: list[str] = []
        seen: set[UUID] = set()
        while node_id is not None and node_id not in seen and node_id in nodes[kind]:
            seen.add(node_id)
            name, node_id = nodes[kind][node_id]
            names.append(name)
        return list(reversed(names))

    have: dict[tuple[UUID | None, str], UUID] = {}
    for m_id, m_name, m_parent in db.execute(
        select(TestModule.id, TestModule.name, TestModule.parent_id).where(
            TestModule.tenant_id == tenant_id, TestModule.project_id == project.id
        )
    ).all():
        have.setdefault((m_parent, m_name), m_id)
    paths = {
        (c.repo_product_id, c.repo_module_id)
        for c in new_cases
        if c.repo_product_id or c.repo_module_id
    }
    made: dict[tuple[Any, str], int] = {}
    for product_id, module_id in sorted(paths, key=str):
        parent: Any = None
        for name in chain("product", product_id) + chain("module", module_id):
            key = (parent, name)
            if key in have:
                parent = have[key]
            else:
                if key not in made:
                    made[key] = len(made)
                    stats.modules += 1
                parent = ("new", made[key])


# --- assigning ------------------------------------------------------------------------------------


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


# --- duplicates ---------------------------------------------------------------------------------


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


# --- create --------------------------------------------------------------------------------------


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


# --- reading -------------------------------------------------------------------------------------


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


def _get(db: Session, actor: Actor, allocation_id: UUID, *, lock: bool = False) -> TestAllocation:
    stmt = select(TestAllocation).where(
        TestAllocation.tenant_id == actor.tenant_id, TestAllocation.id == allocation_id
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    allocation = db.execute(stmt).scalar_one_or_none()
    visible = _visible_project_ids(db, actor)
    if allocation is None or (visible is not None and allocation.project_id not in visible):
        raise NotFoundError("Allocation not found")
    return allocation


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


# --- changing an allocation -----------------------------------------------------------------------


def _writable(
    db: Session, actor: Actor, allocation_id: UUID
) -> tuple[TestAllocation, Project, TestRun]:
    allocation = _get(db, actor, allocation_id, lock=True)
    project = _project(db, actor, allocation.project_id, writable=True)
    execution_service._require_project_access(db, project, actor.role_code, actor.user_id)
    if allocation.status != "active":
        raise ConflictError("This allocation was cancelled")
    run = execution_service._get_run_or_404(db, actor.tenant_id, allocation.test_run_id)
    if run.finished_at is not None:
        raise ConflictError("The test run of this allocation is finished")
    return allocation, project, run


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


# --- when a tester leaves, and reminders (ADR-175) ----------------------------------------------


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


# --- completion (ADR-174) ----------------------------------------------------------------------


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


# --- groups ("everyone does all") -------------------------------------------------------------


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


# --- testers and workload -------------------------------------------------------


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
    return WorkloadOut(testers=out, warn_over=WARN_OVER)
