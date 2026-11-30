"""ADR-167: reusable repository test suites with version history.

A suite is an ordered list of repository test cases. Its name, description and collection are
plain fields; its test cases are versioned: setting a different list writes the next version
(immutable rows), restoring an old version writes a new one from it, and the previous versions
stay. A case in a suite may later be deleted, archived or not approved; the suite still lists it
and says why it cannot be allocated, so nothing disappears silently.

Authorization is the route's permission (`repository.view`, `repository.suite.manage`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import ConflictError, NotFoundError, StaleWriteError, ValidationAppError
from app.models.identity import User
from app.models.repository_suite import RepoSuite, RepoSuiteVersion, RepoSuiteVersionCase
from app.models.test_case import TestCase
from app.schemas.repository_suite import (
    CollectionOut,
    SuiteCaseOut,
    SuiteCasesSet,
    SuiteCompare,
    SuiteCreate,
    SuiteDetail,
    SuiteListResponse,
    SuiteSummary,
    SuiteUpdate,
    SuiteVersionOut,
)
from app.services import test_case_service as tcs

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
_OPT_ALL = {"include_repository": True, "include_deleted": True}


def _audit(
    db: Session, tenant_id: UUID, user_id: UUID, action: str, suite_id: UUID, meta: dict
) -> None:
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action=action,
        entity_type="repository_suite",
        entity_id=suite_id,
        metadata=meta,
    )


def _get_suite(db: Session, tenant_id: UUID, suite_id: UUID, *, lock: bool = False) -> RepoSuite:
    stmt = select(RepoSuite).where(RepoSuite.tenant_id == tenant_id, RepoSuite.id == suite_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    suite = db.execute(stmt).scalar_one_or_none()
    if suite is None:
        raise NotFoundError("Test suite not found")
    return suite


def _version_rows(db: Session, suite_id: UUID, version: int) -> list[RepoSuiteVersionCase]:
    return list(
        db.execute(
            select(RepoSuiteVersionCase)
            .join(RepoSuiteVersion, RepoSuiteVersion.id == RepoSuiteVersionCase.suite_version_id)
            .where(
                RepoSuiteVersion.suite_id == suite_id, RepoSuiteVersion.version_number == version
            )
            .order_by(RepoSuiteVersionCase.position)
        )
        .scalars()
        .all()
    )


def _case_infos(db: Session, tenant_id: UUID, ids: list[UUID]) -> dict[UUID, TestCase]:
    """The cases by id, deleted ones included (their problem is reported, not hidden)."""
    if not ids:
        return {}
    rows = db.execute(
        select(TestCase)
        .where(
            TestCase.tenant_id == tenant_id,
            TestCase.scope == "repository",
            TestCase.id.in_(ids),
        )
        .execution_options(**_OPT_ALL)
    ).scalars()
    return {c.id: c for c in rows}


def case_problem(case: TestCase | None) -> str | None:
    """Why a repository case cannot be allocated now, or None when it can."""
    if case is None:
        return "No longer exists"
    if case.deleted_at is not None:
        return "Deleted"
    if case.archived_at is not None:
        return "Archived"
    if case.status != "approved":
        return f"Not approved yet ({case.status.replace('_', ' ')})"
    return None


def _case_out(position: int, case_id: UUID, case: TestCase | None) -> SuiteCaseOut:
    problem = case_problem(case)
    return SuiteCaseOut(
        position=position,
        test_case_id=case_id,
        display_id=case.display_id if case else None,
        title=case.title if case else None,
        priority=case.priority if case else None,
        status=case.status if case else None,
        problem=problem,
        allocatable=problem is None,
    )


def _validate_new_members(db: Session, tenant_id: UUID, ids: list[UUID]) -> None:
    """Members must be live repository cases of this organization (not deleted, not archived)."""
    if len(set(ids)) != len(ids):
        raise ValidationAppError("A test case can be in a suite only once")
    infos = _case_infos(db, tenant_id, ids)
    bad: list[str] = []
    for case_id in ids:
        case = infos.get(case_id)
        if case is None:
            bad.append(f"{case_id}: not a repository test case")
        elif case.deleted_at is not None or case.archived_at is not None:
            bad.append(f"{case.display_id}: {'deleted' if case.deleted_at else 'archived'}")
    if bad:
        raise ValidationAppError(
            "These test cases cannot be added: " + "; ".join(bad[:10]),
            fields={"test_case_ids": "invalid"},
        )


def _summary(db: Session, tenant_id: UUID, suite: RepoSuite) -> SuiteSummary:
    rows = _version_rows(db, suite.id, suite.current_version)
    infos = _case_infos(db, tenant_id, [r.test_case_id for r in rows])
    allocatable = sum(1 for r in rows if case_problem(infos.get(r.test_case_id)) is None)
    return SuiteSummary(
        id=suite.id,
        name=suite.name,
        description=suite.description,
        collection=suite.collection,
        current_version=suite.current_version,
        case_count=len(rows),
        allocatable_count=allocatable,
        archived_at=suite.archived_at,
        created_at=suite.created_at,
        updated_at=suite.updated_at,
    )


def _write_version(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    suite: RepoSuite,
    version_number: int,
    ids: list[UUID],
    note: str | None,
) -> None:
    version = RepoSuiteVersion(
        tenant_id=tenant_id,
        suite_id=suite.id,
        version_number=version_number,
        note=note,
        case_count=len(ids),
        created_by=user_id,
    )
    db.add(version)
    db.flush()
    for position, case_id in enumerate(ids, start=1):
        db.add(
            RepoSuiteVersionCase(
                tenant_id=tenant_id,
                suite_version_id=version.id,
                test_case_id=case_id,
                position=position,
            )
        )
    db.flush()
    suite.current_version = version_number
    suite.updated_at = datetime.now(UTC)


def _name_taken(db: Session, tenant_id: UUID, name: str, exclude: UUID | None = None) -> bool:
    stmt = select(RepoSuite.id).where(
        RepoSuite.tenant_id == tenant_id,
        func.lower(RepoSuite.name) == name.strip().lower(),
        RepoSuite.archived_at.is_(None),
    )
    if exclude is not None:
        stmt = stmt.where(RepoSuite.id != exclude)
    return db.execute(stmt).first() is not None


def get_suite(
    db: Session, tenant_id: UUID, suite_id: UUID, version: int | None = None
) -> SuiteDetail:
    set_tenant_context(db, str(tenant_id))  # the caller may just have committed
    suite = _get_suite(db, tenant_id, suite_id)
    number = version or suite.current_version
    if number > suite.current_version or number < 1:
        raise NotFoundError(f"Version {number} not found")
    rows = _version_rows(db, suite.id, number)
    infos = _case_infos(db, tenant_id, [r.test_case_id for r in rows])
    summary = _summary(db, tenant_id, suite)
    return SuiteDetail(
        **summary.model_dump(),
        version_number=number,
        cases=[_case_out(r.position, r.test_case_id, infos.get(r.test_case_id)) for r in rows],
        is_current=number == suite.current_version,
    )


def list_suites(
    db: Session,
    tenant_id: UUID,
    *,
    search: str | None,
    collection: str | None,
    archived: bool,
    page: int,
    page_size: int,
) -> SuiteListResponse:
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    page = max(page, 1)
    stmt = select(RepoSuite).where(RepoSuite.tenant_id == tenant_id)
    stmt = stmt.where(
        RepoSuite.archived_at.is_not(None) if archived else RepoSuite.archived_at.is_(None)
    )
    if collection:
        stmt = stmt.where(func.lower(RepoSuite.collection) == collection.strip().lower())
    if search and search.strip():
        like = tcs._like_pattern(search.strip())
        stmt = stmt.where(RepoSuite.name.ilike(like, escape="\\"))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(func.lower(RepoSuite.name))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return SuiteListResponse(
        items=[_summary(db, tenant_id, s) for s in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def list_collections(db: Session, tenant_id: UUID) -> list[CollectionOut]:
    rows = db.execute(
        select(RepoSuite.collection, func.count(RepoSuite.id))
        .where(RepoSuite.tenant_id == tenant_id, RepoSuite.archived_at.is_(None))
        .group_by(RepoSuite.collection)
        .order_by(RepoSuite.collection.asc().nulls_last())
    ).all()
    return [CollectionOut(name=name, suite_count=n) for name, n in rows]


def create_suite(db: Session, tenant_id: UUID, user_id: UUID, req: SuiteCreate) -> SuiteDetail:
    if _name_taken(db, tenant_id, req.name):
        raise ConflictError(f"A test suite named '{req.name}' already exists")
    _validate_new_members(db, tenant_id, req.test_case_ids)
    suite = RepoSuite(
        tenant_id=tenant_id,
        name=req.name,
        description=req.description,
        collection=req.collection,
        current_version=1,
        created_by=user_id,
    )
    try:
        with db.begin_nested():
            db.add(suite)
            db.flush()
    except IntegrityError:
        raise ConflictError(f"A test suite named '{req.name}' already exists") from None
    _write_version(db, tenant_id, user_id, suite, 1, req.test_case_ids, req.note or "Created")
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.suite.created",
        suite.id,
        {"name": suite.name, "case_count": len(req.test_case_ids)},
    )
    db.commit()
    return get_suite(db, tenant_id, suite.id)


def update_suite(
    db: Session, tenant_id: UUID, user_id: UUID, suite_id: UUID, req: SuiteUpdate
) -> SuiteDetail:
    suite = _get_suite(db, tenant_id, suite_id, lock=True)
    changes = req.model_dump(exclude_unset=True)
    if suite.archived_at is not None:
        raise ConflictError("This test suite is archived. Restore it first.")
    if "name" in changes and changes["name"] is not None:
        if _name_taken(db, tenant_id, changes["name"], suite.id):
            raise ConflictError(f"A test suite named '{changes['name']}' already exists")
        suite.name = changes["name"]
    if "description" in changes:
        suite.description = changes["description"]
    if "collection" in changes:
        suite.collection = changes["collection"]
    suite.updated_at = datetime.now(UTC)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A test suite with that name already exists") from None
    _audit(
        db, tenant_id, user_id, "repository.suite.updated", suite.id, {"fields": sorted(changes)}
    )
    db.commit()
    return get_suite(db, tenant_id, suite.id)


def set_cases(
    db: Session, tenant_id: UUID, user_id: UUID, suite_id: UUID, req: SuiteCasesSet
) -> SuiteDetail:
    suite = _get_suite(db, tenant_id, suite_id, lock=True)
    if suite.archived_at is not None:
        raise ConflictError("This test suite is archived. Restore it first.")
    if req.expected_version is not None and req.expected_version != suite.current_version:
        raise StaleWriteError(
            "This test suite was changed by someone else after you opened it, so nothing was "
            "saved. Look at the latest version, then try again."
        )
    current = [r.test_case_id for r in _version_rows(db, suite.id, suite.current_version)]
    if req.test_case_ids == current:
        db.rollback()  # releases the lock; the suite object is stale now, so use the id
        return get_suite(db, tenant_id, suite_id)  # nothing changed: no new version
    # Cases already in the suite may stay even if archived since; only new ones are checked.
    newcomers = [c for c in req.test_case_ids if c not in set(current)]
    _validate_new_members(db, tenant_id, newcomers)
    if len(set(req.test_case_ids)) != len(req.test_case_ids):
        raise ValidationAppError("A test case can be in a suite only once")
    number = suite.current_version + 1
    _write_version(db, tenant_id, user_id, suite, number, req.test_case_ids, req.note)
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.suite.cases_changed",
        suite.id,
        {
            "version": number,
            "added": len(set(req.test_case_ids) - set(current)),
            "removed": len(set(current) - set(req.test_case_ids)),
            "case_count": len(req.test_case_ids),
        },
    )
    db.commit()
    return get_suite(db, tenant_id, suite.id)


def list_versions(db: Session, tenant_id: UUID, suite_id: UUID) -> list[SuiteVersionOut]:
    _get_suite(db, tenant_id, suite_id)
    rows = db.execute(
        select(RepoSuiteVersion, User.name)
        .outerjoin(User, User.id == RepoSuiteVersion.created_by)
        .where(RepoSuiteVersion.tenant_id == tenant_id, RepoSuiteVersion.suite_id == suite_id)
        .order_by(RepoSuiteVersion.version_number.desc())
    ).all()
    return [
        SuiteVersionOut(
            version_number=v.version_number,
            case_count=v.case_count,
            note=v.note,
            created_by=v.created_by,
            created_by_name=name,
            created_at=v.created_at,
        )
        for v, name in rows
    ]


def compare_versions(
    db: Session, tenant_id: UUID, suite_id: UUID, from_version: int, to_version: int
) -> SuiteCompare:
    suite = _get_suite(db, tenant_id, suite_id)
    for number in (from_version, to_version):
        if not 1 <= number <= suite.current_version:
            raise NotFoundError(f"Version {number} not found")
    a = _version_rows(db, suite.id, from_version)
    b = _version_rows(db, suite.id, to_version)
    ids_a, ids_b = [r.test_case_id for r in a], [r.test_case_id for r in b]
    infos = _case_infos(db, tenant_id, list({*ids_a, *ids_b}))
    removed = [r for r in a if r.test_case_id not in set(ids_b)]
    added = [r for r in b if r.test_case_id not in set(ids_a)]
    common_a = [i for i in ids_a if i in set(ids_b)]
    common_b = [i for i in ids_b if i in set(ids_a)]
    return SuiteCompare(
        from_version=from_version,
        to_version=to_version,
        added=[_case_out(r.position, r.test_case_id, infos.get(r.test_case_id)) for r in added],
        removed=[_case_out(r.position, r.test_case_id, infos.get(r.test_case_id)) for r in removed],
        reordered=common_a != common_b,
        unchanged=len(common_a),
    )


def restore_version(
    db: Session, tenant_id: UUID, user_id: UUID, suite_id: UUID, version: int, note: str | None
) -> SuiteDetail:
    """A new version with the cases of an old one (cases deleted or archived since are left
    out). History is never rewritten."""
    suite = _get_suite(db, tenant_id, suite_id, lock=True)
    if suite.archived_at is not None:
        raise ConflictError("This test suite is archived. Restore it first.")
    if not 1 <= version <= suite.current_version:
        raise NotFoundError(f"Version {version} not found")
    if version == suite.current_version:
        raise ConflictError("That is already the current version")
    old = [r.test_case_id for r in _version_rows(db, suite.id, version)]
    infos = _case_infos(db, tenant_id, old)
    keep = [
        c
        for c in old
        if (c in infos and infos[c].deleted_at is None and infos[c].archived_at is None)
    ]
    number = suite.current_version + 1
    _write_version(
        db, tenant_id, user_id, suite, number, keep, note or f"Restored from version {version}"
    )
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.suite.version_restored",
        suite.id,
        {"from_version": version, "version": number, "dropped": len(old) - len(keep)},
    )
    db.commit()
    return get_suite(db, tenant_id, suite.id)


def archive_suite(db: Session, tenant_id: UUID, user_id: UUID, suite_id: UUID) -> SuiteDetail:
    suite = _get_suite(db, tenant_id, suite_id, lock=True)
    if suite.archived_at is not None:
        raise ConflictError("This test suite is already archived")
    suite.archived_at = datetime.now(UTC)
    suite.archived_by = user_id
    _audit(db, tenant_id, user_id, "repository.suite.archived", suite.id, {})
    db.commit()
    return get_suite(db, tenant_id, suite.id)


def restore_suite(db: Session, tenant_id: UUID, user_id: UUID, suite_id: UUID) -> SuiteDetail:
    suite = _get_suite(db, tenant_id, suite_id, lock=True)
    if suite.archived_at is None:
        raise ConflictError("This test suite is not archived")
    if _name_taken(db, tenant_id, suite.name, suite.id):
        raise ConflictError(
            f"Another test suite is called '{suite.name}'. Rename one of them first."
        )
    suite.archived_at = None
    suite.archived_by = None
    _audit(db, tenant_id, user_id, "repository.suite.restored", suite.id, {})
    db.commit()
    return get_suite(db, tenant_id, suite.id)


def current_case_ids(db: Session, tenant_id: UUID, suite: RepoSuite) -> list[UUID]:
    """The cases of the suite's current version, in order (used by allocation)."""
    return [r.test_case_id for r in _version_rows(db, suite.id, suite.current_version)]
