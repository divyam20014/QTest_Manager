"""Finding the repository cases an allocation draws from and copying them into the project."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.concurrency import bump_row_version
from app.core.errors import (
    ConflictError,
    NotFoundError,
    ValidationAppError,
)
from app.models.project import Project
from app.models.repository_suite import RepoSuite
from app.models.test_case import TestCase, TestCaseVersion
from app.models.test_module import TestModule
from app.schemas.allocation import (
    AllocationCreate,
    Problem,
    ScopeSelection,
)
from app.schemas.test_case import StepIn
from app.services import (
    display_id_service,
)
from app.services import repository_suite_service as suites
from app.services import test_case_service as tcs
from app.services.allocation_service.common import (
    _CHUNK,
    Actor,
    _Source,
    _Stats,
)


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
