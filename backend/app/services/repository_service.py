"""ADR-164: the tenant test case repository (hierarchy, cases, bulk, copy from the global
library).

A repository case is a `test_cases` row with scope='repository' and no project, so the
existing version tables, template fields, display ids and tenant-configurable options are
reused, not duplicated. Every query on TestCase here passes
`execution_options(include_repository=True)`; the project modules never do, so they cannot
see these rows (models/soft_delete.py).

Authorization is the route's permission (`repository.*`); there is no project to check.
Tenant isolation is row-level security plus the explicit `tenant_id` filters below.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_diff import audit_diff
from app.core.concurrency import bump_row_version, check_row_version
from app.core.db import set_tenant_context
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationAppError
from app.core.field_standards import DEFAULT_AUTOMATION_STATUS
from app.models.allocation import TestAllocationItem
from app.models.execution import TestRunCase
from app.models.global_library import GlobalTestCase, GlobalTestCaseVersion
from app.models.global_library import GlobalTestCaseVersionStep as GlobalStep
from app.models.identity import User
from app.models.repository import RepoDomain, RepoModule, RepoProduct
from app.models.test_case import TestCase, TestCaseVersion, TestCaseVersionStep
from app.schemas.repository import (
    CopyFromGlobalRequest,
    CopyFromGlobalResult,
    CopyItem,
    DomainCreate,
    DomainOut,
    DomainUpdate,
    HierarchyOut,
    ModuleCreate,
    ModuleOut,
    ModuleUpdate,
    PathItem,
    ProductCreate,
    ProductOut,
    ProductUpdate,
    RepoBulkItem,
    RepoBulkRequest,
    RepoBulkResult,
    RepoCaseCreate,
    RepoCaseListResponse,
    RepoCaseOut,
    RepoCaseSummary,
    RepoCaseUpdate,
    RepoTrashItem,
    RepoTrashResponse,
)
from app.schemas.test_case import StepIn
from app.services import display_id_service, field_option_service, plan_limits
from app.services import test_case_service as tcs

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
_OPT = {"include_repository": True}
_SORTS: dict[str, Any] = {
    "created": TestCase.created_at.desc(),
    "id": TestCase.display_seq.asc(),
    "title": func.lower(TestCase.title).asc(),
    "priority": TestCase.priority.asc(),
}


# --- hierarchy -----------------------------------------------------------------------------


def _live(model: Any, tenant_id: UUID):  # type: ignore[no-untyped-def]
    return (model.tenant_id == tenant_id) & (model.deleted_at.is_(None))


def _get_node(db: Session, model: Any, tenant_id: UUID, node_id: UUID, noun: str, *, lock=False):  # type: ignore[no-untyped-def]
    stmt = select(model).where(_live(model, tenant_id), model.id == node_id)
    if lock:
        stmt = stmt.with_for_update()
    node = db.execute(stmt).scalar_one_or_none()
    if node is None:
        raise NotFoundError(f"{noun} not found")
    return node


def _name_taken(
    db: Session, model: Any, tenant_id: UUID, name: str, scope: list, exclude=None
) -> bool:  # type: ignore[no-untyped-def]
    stmt = select(model.id).where(
        _live(model, tenant_id), func.lower(model.name) == name.strip().lower(), *scope
    )
    if exclude is not None:
        stmt = stmt.where(model.id != exclude)
    return db.execute(stmt).first() is not None


def _insert_node(db: Session, node: Any, noun: str, name: str) -> None:  # type: ignore[no-untyped-def]
    """A racing duplicate is caught by the unique index and reported like the pre-check."""
    try:
        with db.begin_nested():
            db.add(node)
            db.flush()
    except IntegrityError:
        raise ConflictError(f"A {noun} named '{name}' already exists here") from None


def _audit(
    db: Session, tenant_id: UUID, user_id: UUID, action: str, entity: UUID, meta: dict
) -> None:
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action=action,
        entity_type="test_case" if action.startswith("repository.testcase") else "repository_node",
        entity_id=entity,
        metadata=meta,
    )


def is_assignee_scoped(role_code: str, permissions: set[str]) -> bool:
    """A tester (tier) who can neither edit nor approve in the repository sees only what was
    allocated to them. An approver has to see the cases that wait for them."""
    return (
        role_code == "tester"
        and "repository.edit" not in permissions
        and "repository.approve" not in permissions
    )


def assigned_case_ids(tenant_id: UUID, user_id: UUID) -> Any:
    """Subquery: repository cases that were allocated to this user (any status of the work)."""
    return (
        select(TestAllocationItem.repo_case_id)
        .join(TestRunCase, TestRunCase.id == TestAllocationItem.run_case_id)
        .where(TestAllocationItem.tenant_id == tenant_id, TestRunCase.assigned_to == user_id)
    )


def get_hierarchy(db: Session, tenant_id: UUID, assignee_id: UUID | None = None) -> HierarchyOut:
    domains = (
        db.execute(
            select(RepoDomain)
            .where(_live(RepoDomain, tenant_id))
            .order_by(func.lower(RepoDomain.name))
        )
        .scalars()
        .all()
    )
    products = (
        db.execute(
            select(RepoProduct)
            .where(_live(RepoProduct, tenant_id))
            .order_by(func.lower(RepoProduct.name))
        )
        .scalars()
        .all()
    )
    modules = (
        db.execute(
            select(RepoModule)
            .where(_live(RepoModule, tenant_id))
            .order_by(func.lower(RepoModule.name))
        )
        .scalars()
        .all()
    )

    visible = (
        TestCase.id.in_(assigned_case_ids(tenant_id, assignee_id))
        if assignee_id is not None
        else True
    )

    def counts(column: Any) -> dict[UUID, int]:
        rows = db.execute(
            select(column, func.count())
            .where(
                TestCase.tenant_id == tenant_id,
                TestCase.scope == "repository",
                TestCase.archived_at.is_(None),
                column.is_not(None),
                visible,
            )
            .group_by(column)
            .execution_options(**_OPT)
        ).all()
        return {k: n for k, n in rows}

    by_domain = counts(TestCase.repo_domain_id)
    by_product = counts(TestCase.repo_product_id)
    by_module = counts(TestCase.repo_module_id)

    def rolled(nodes: Sequence[Any], direct: dict[UUID, int]) -> dict[UUID, int]:
        """A node counts the cases on it and on everything below it."""
        children: dict[UUID | None, list[Any]] = {}
        for n in nodes:
            children.setdefault(n.parent_id, []).append(n)

        def total(node: Any) -> int:
            return direct.get(node.id, 0) + sum(total(c) for c in children.get(node.id, []))

        return {n.id: total(n) for n in nodes}

    product_totals = rolled(products, by_product)
    module_totals = rolled(modules, by_module)
    unclassified = db.execute(
        select(func.count(TestCase.id))
        .where(
            TestCase.tenant_id == tenant_id,
            TestCase.scope == "repository",
            TestCase.archived_at.is_(None),
            TestCase.repo_domain_id.is_(None),
            visible,
        )
        .execution_options(**_OPT)
    ).scalar_one()
    if assignee_id is not None:
        # Only the structure that leads to an allocated case: a node with none of its own
        # (or below it) is left out, so the tester never sees the rest of the repository.
        product_totals = {k: v for k, v in product_totals.items() if v}
        module_totals = {k: v for k, v in module_totals.items() if v}
        products = [p for p in products if p.id in product_totals]
        modules = [m for m in modules if m.id in module_totals]
        domain_ids = {p.domain_id for p in products} | {k for k, v in by_domain.items() if v}
        domains = [d for d in domains if d.id in domain_ids]
    return HierarchyOut(
        domains=[
            DomainOut(
                id=d.id, name=d.name, description=d.description, case_count=by_domain.get(d.id, 0)
            )
            for d in domains
        ],
        products=[
            ProductOut(
                id=p.id,
                domain_id=p.domain_id,
                parent_id=p.parent_id,
                name=p.name,
                description=p.description,
                case_count=product_totals[p.id],
            )
            for p in products
        ],
        modules=[
            ModuleOut(
                id=m.id,
                product_id=m.product_id,
                parent_id=m.parent_id,
                name=m.name,
                description=m.description,
                case_count=module_totals[m.id],
            )
            for m in modules
        ],
        unclassified_count=unclassified,
    )


def _domain_out(domain: RepoDomain, count: int = 0) -> DomainOut:
    return DomainOut(
        id=domain.id, name=domain.name, description=domain.description, case_count=count
    )


def create_domain(db: Session, tenant_id: UUID, user_id: UUID, req: DomainCreate) -> DomainOut:
    if _name_taken(db, RepoDomain, tenant_id, req.name, []):
        raise ConflictError(f"A domain named '{req.name}' already exists")
    domain = RepoDomain(
        tenant_id=tenant_id, name=req.name, description=req.description, created_by=user_id
    )
    _insert_node(db, domain, "domain", req.name)
    _audit(db, tenant_id, user_id, "repository.domain.created", domain.id, {"name": req.name})
    db.commit()
    return _domain_out(domain)


def update_domain(
    db: Session, tenant_id: UUID, user_id: UUID, domain_id: UUID, req: DomainUpdate
) -> DomainOut:
    domain = _get_node(db, RepoDomain, tenant_id, domain_id, "Domain", lock=True)
    changes = req.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is not None:
        if _name_taken(db, RepoDomain, tenant_id, changes["name"], [], domain.id):
            raise ConflictError(f"A domain named '{changes['name']}' already exists")
        domain.name = changes["name"]
    if "description" in changes:
        domain.description = changes["description"]
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A domain with that name already exists") from None
    _audit(
        db, tenant_id, user_id, "repository.domain.updated", domain.id, {"fields": sorted(changes)}
    )
    db.commit()
    return _domain_out(domain)


def _require_empty(db: Session, tenant_id: UUID, noun: str, children: int, cases: int) -> None:
    if children or cases:
        parts = []
        if children:
            parts.append(f"{children} item(s) under it")
        if cases:
            parts.append(f"{cases} test case(s)")
        raise ConflictError(
            f"This {noun} still has {' and '.join(parts)}. Move or delete them first."
        )


def _case_count(db: Session, tenant_id: UUID, column: Any, ids: Sequence[UUID]) -> int:
    return db.execute(
        select(func.count(TestCase.id))
        .where(TestCase.tenant_id == tenant_id, TestCase.scope == "repository", column.in_(ids))
        .execution_options(**_OPT)
    ).scalar_one()


def _cascade_cases(
    db: Session, tenant_id: UUID, column: Any, ids: Sequence[UUID]
) -> list[TestCase]:  # type: ignore[no-untyped-def]
    """The repository cases (archived ones too) placed at or under these nodes, locked. A case
    in review blocks the whole cascade so nothing is half deleted."""
    cases = list(
        db.execute(
            select(TestCase)
            .where(
                TestCase.tenant_id == tenant_id,
                TestCase.scope == "repository",
                column.in_(ids),
            )
            .with_for_update()
            .execution_options(populate_existing=True, **_OPT)
        )
        .scalars()
        .all()
    )
    in_review = sum(1 for c in cases if c.status == "ready_for_review")
    if in_review:
        raise ConflictError(
            f"{in_review} test case(s) are in review. Withdraw the review before deleting."
        )
    return cases


def _cascade_remove(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    cases: list[TestCase],
    nodes: Sequence[tuple[Any, str]],
) -> None:
    now = datetime.now(UTC)
    for case in cases:
        _remove(db, tenant_id, user_id, case)
    for node, action in nodes:
        node.deleted_at = now
        _audit(db, tenant_id, user_id, action, node.id, {"name": node.name, "cascade": True})


def delete_domain(
    db: Session, tenant_id: UUID, user_id: UUID, domain_id: UUID, *, cascade: bool = False
) -> None:
    domain = _get_node(db, RepoDomain, tenant_id, domain_id, "Domain", lock=True)
    products = (
        db.execute(
            select(RepoProduct).where(
                _live(RepoProduct, tenant_id), RepoProduct.domain_id == domain.id
            )
        )
        .scalars()
        .all()
    )
    if cascade:
        modules: list[RepoModule] = []
        if products:
            modules = list(
                db.execute(
                    select(RepoModule).where(
                        _live(RepoModule, tenant_id),
                        RepoModule.product_id.in_([p.id for p in products]),
                    )
                )
                .scalars()
                .all()
            )
        cases = _cascade_cases(db, tenant_id, TestCase.repo_domain_id, [domain.id])
        _cascade_remove(
            db,
            tenant_id,
            user_id,
            cases,
            [(m, "repository.module.deleted") for m in modules]
            + [(p, "repository.product.deleted") for p in products]
            + [(domain, "repository.domain.deleted")],
        )
        db.commit()
        return
    _require_empty(
        db,
        tenant_id,
        "domain",
        len(products),
        _case_count(db, tenant_id, TestCase.repo_domain_id, [domain.id]),
    )
    domain.deleted_at = datetime.now(UTC)
    _audit(db, tenant_id, user_id, "repository.domain.deleted", domain.id, {"name": domain.name})
    db.commit()


def _product_out(p: RepoProduct, count: int = 0) -> ProductOut:
    return ProductOut(
        id=p.id,
        domain_id=p.domain_id,
        parent_id=p.parent_id,
        name=p.name,
        description=p.description,
        case_count=count,
    )


def create_product(db: Session, tenant_id: UUID, user_id: UUID, req: ProductCreate) -> ProductOut:
    domain = _get_node(db, RepoDomain, tenant_id, req.domain_id, "Domain")
    if req.parent_id is not None:
        parent = _get_node(db, RepoProduct, tenant_id, req.parent_id, "Parent product")
        if parent.domain_id != domain.id:
            raise ValidationAppError("A sub-product must be in the same domain as its product")
    scope = [RepoProduct.domain_id == domain.id]
    scope.append(
        RepoProduct.parent_id == req.parent_id
        if req.parent_id is not None
        else RepoProduct.parent_id.is_(None)
    )
    if _name_taken(db, RepoProduct, tenant_id, req.name, scope):
        raise ConflictError(f"A product named '{req.name}' already exists here")
    product = RepoProduct(
        tenant_id=tenant_id,
        domain_id=domain.id,
        parent_id=req.parent_id,
        name=req.name,
        description=req.description,
        created_by=user_id,
    )
    _insert_node(db, product, "product", req.name)
    _audit(db, tenant_id, user_id, "repository.product.created", product.id, {"name": req.name})
    db.commit()
    return _product_out(product)


def update_product(
    db: Session, tenant_id: UUID, user_id: UUID, product_id: UUID, req: ProductUpdate
) -> ProductOut:
    product = _get_node(db, RepoProduct, tenant_id, product_id, "Product", lock=True)
    changes = req.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is not None:
        scope = [RepoProduct.domain_id == product.domain_id]
        scope.append(
            RepoProduct.parent_id == product.parent_id
            if product.parent_id is not None
            else RepoProduct.parent_id.is_(None)
        )
        if _name_taken(db, RepoProduct, tenant_id, changes["name"], scope, product.id):
            raise ConflictError(f"A product named '{changes['name']}' already exists here")
        product.name = changes["name"]
    if "description" in changes:
        product.description = changes["description"]
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A product with that name already exists here") from None
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.product.updated",
        product.id,
        {"fields": sorted(changes)},
    )
    db.commit()
    return _product_out(product)


def delete_product(
    db: Session, tenant_id: UUID, user_id: UUID, product_id: UUID, *, cascade: bool = False
) -> None:
    product = _get_node(db, RepoProduct, tenant_id, product_id, "Product", lock=True)
    if cascade:
        product_ids = _descendant_ids(db, RepoProduct, tenant_id, product.id)
        products = (
            db.execute(select(RepoProduct).where(RepoProduct.id.in_(product_ids))).scalars().all()
        )
        modules = (
            db.execute(
                select(RepoModule).where(
                    _live(RepoModule, tenant_id), RepoModule.product_id.in_(product_ids)
                )
            )
            .scalars()
            .all()
        )
        cases = _cascade_cases(db, tenant_id, TestCase.repo_product_id, product_ids)
        # Sub-products go before the product itself, matching how they were nested.
        ordered = [p for p in products if p.id != product.id] + [product]
        _cascade_remove(
            db,
            tenant_id,
            user_id,
            cases,
            [(m, "repository.module.deleted") for m in modules]
            + [(p, "repository.product.deleted") for p in ordered],
        )
        db.commit()
        return
    subs = db.execute(
        select(func.count(RepoProduct.id)).where(
            _live(RepoProduct, tenant_id), RepoProduct.parent_id == product.id
        )
    ).scalar_one()
    modules = db.execute(
        select(func.count(RepoModule.id)).where(
            _live(RepoModule, tenant_id), RepoModule.product_id == product.id
        )
    ).scalar_one()
    _require_empty(
        db,
        tenant_id,
        "product",
        subs + modules,
        _case_count(db, tenant_id, TestCase.repo_product_id, [product.id]),
    )
    product.deleted_at = datetime.now(UTC)
    _audit(db, tenant_id, user_id, "repository.product.deleted", product.id, {"name": product.name})
    db.commit()


def _module_out(m: RepoModule, count: int = 0) -> ModuleOut:
    return ModuleOut(
        id=m.id,
        product_id=m.product_id,
        parent_id=m.parent_id,
        name=m.name,
        description=m.description,
        case_count=count,
    )


def create_module(db: Session, tenant_id: UUID, user_id: UUID, req: ModuleCreate) -> ModuleOut:
    product = _get_node(db, RepoProduct, tenant_id, req.product_id, "Product")
    if req.parent_id is not None:
        parent = _get_node(db, RepoModule, tenant_id, req.parent_id, "Parent module")
        if parent.product_id != product.id:
            raise ValidationAppError("A submodule must be in the same product as its module")
    scope = [RepoModule.product_id == product.id]
    scope.append(
        RepoModule.parent_id == req.parent_id
        if req.parent_id is not None
        else RepoModule.parent_id.is_(None)
    )
    if _name_taken(db, RepoModule, tenant_id, req.name, scope):
        raise ConflictError(f"A module named '{req.name}' already exists here")
    module = RepoModule(
        tenant_id=tenant_id,
        product_id=product.id,
        parent_id=req.parent_id,
        name=req.name,
        description=req.description,
        created_by=user_id,
    )
    _insert_node(db, module, "module", req.name)
    _audit(db, tenant_id, user_id, "repository.module.created", module.id, {"name": req.name})
    db.commit()
    return _module_out(module)


def update_module(
    db: Session, tenant_id: UUID, user_id: UUID, module_id: UUID, req: ModuleUpdate
) -> ModuleOut:
    module = _get_node(db, RepoModule, tenant_id, module_id, "Module", lock=True)
    changes = req.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is not None:
        scope = [RepoModule.product_id == module.product_id]
        scope.append(
            RepoModule.parent_id == module.parent_id
            if module.parent_id is not None
            else RepoModule.parent_id.is_(None)
        )
        if _name_taken(db, RepoModule, tenant_id, changes["name"], scope, module.id):
            raise ConflictError(f"A module named '{changes['name']}' already exists here")
        module.name = changes["name"]
    if "description" in changes:
        module.description = changes["description"]
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A module with that name already exists here") from None
    _audit(
        db, tenant_id, user_id, "repository.module.updated", module.id, {"fields": sorted(changes)}
    )
    db.commit()
    return _module_out(module)


def delete_module(
    db: Session, tenant_id: UUID, user_id: UUID, module_id: UUID, *, cascade: bool = False
) -> None:
    module = _get_node(db, RepoModule, tenant_id, module_id, "Module", lock=True)
    if cascade:
        module_ids = _descendant_ids(db, RepoModule, tenant_id, module.id)
        modules = (
            db.execute(select(RepoModule).where(RepoModule.id.in_(module_ids))).scalars().all()
        )
        cases = _cascade_cases(db, tenant_id, TestCase.repo_module_id, module_ids)
        ordered = [m for m in modules if m.id != module.id] + [module]
        _cascade_remove(
            db, tenant_id, user_id, cases, [(m, "repository.module.deleted") for m in ordered]
        )
        db.commit()
        return
    subs = db.execute(
        select(func.count(RepoModule.id)).where(
            _live(RepoModule, tenant_id), RepoModule.parent_id == module.id
        )
    ).scalar_one()
    _require_empty(
        db,
        tenant_id,
        "module",
        subs,
        _case_count(db, tenant_id, TestCase.repo_module_id, [module.id]),
    )
    module.deleted_at = datetime.now(UTC)
    _audit(db, tenant_id, user_id, "repository.module.deleted", module.id, {"name": module.name})
    db.commit()


def _descendant_ids(db: Session, model: Any, tenant_id: UUID, root: UUID) -> list[UUID]:  # type: ignore[no-untyped-def]
    rows = db.execute(select(model.id, model.parent_id).where(_live(model, tenant_id))).all()
    children: dict[UUID | None, list[UUID]] = {}
    for node_id, parent_id in rows:
        children.setdefault(parent_id, []).append(node_id)
    found, stack = [root], [root]
    while stack:
        for child in children.get(stack.pop(), []):
            found.append(child)
            stack.append(child)
    return found


# --- position ------------------------------------------------------------------------------


def resolve_position(
    db: Session,
    tenant_id: UUID,
    domain_id: UUID | None,
    product_id: UUID | None,
    module_id: UUID | None,
) -> tuple[UUID | None, UUID | None, UUID | None]:
    """A position is validated as a whole and its ancestors are filled in: a module implies
    its product and domain, a product implies its domain. A value that disagrees with its
    parent is refused."""
    module = product = domain = None
    if module_id is not None:
        module = _get_node(db, RepoModule, tenant_id, module_id, "Module")
        product_id = _agree(product_id, module.product_id, "product", "module")
    if product_id is not None:
        product = _get_node(db, RepoProduct, tenant_id, product_id, "Product")
        domain_id = _agree(domain_id, product.domain_id, "domain", "product")
    if domain_id is not None:
        domain = _get_node(db, RepoDomain, tenant_id, domain_id, "Domain")
    return (
        domain.id if domain else None,
        product.id if product else None,
        module.id if module else None,
    )


def _agree(given: UUID | None, actual: UUID, noun: str, parent: str) -> UUID:
    if given is not None and given != actual:
        raise ValidationAppError(f"The {noun} does not match the selected {parent}")
    return actual


# --- cases ---------------------------------------------------------------------------------


def _get_case(db: Session, tenant_id: UUID, case_id: UUID, *, lock: bool = False) -> TestCase:
    stmt = select(TestCase).where(
        TestCase.tenant_id == tenant_id, TestCase.id == case_id, TestCase.scope == "repository"
    )
    stmt = stmt.execution_options(**_OPT)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True, **_OPT)
    case = db.execute(stmt).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Test case not found")
    return case


def _path(node: Any) -> PathItem | None:
    return PathItem(id=node.id, name=node.name) if node is not None else None


def _summaries(db: Session, tenant_id: UUID, cases: list[TestCase]) -> list[RepoCaseSummary]:
    if not cases:
        return []

    def named(model: Any, ids: set[UUID | None]) -> dict[UUID, Any]:
        wanted = [i for i in ids if i is not None]
        if not wanted:
            return {}
        rows = db.execute(select(model).where(model.tenant_id == tenant_id, model.id.in_(wanted)))
        return {n.id: n for n in rows.scalars()}

    domains = named(RepoDomain, {c.repo_domain_id for c in cases})
    products = named(RepoProduct, {c.repo_product_id for c in cases})
    modules = named(RepoModule, {c.repo_module_id for c in cases})
    versions = {
        v.id: v.version_number
        for v in db.execute(
            select(TestCaseVersion).where(
                TestCaseVersion.id.in_(
                    [c.current_version_id for c in cases if c.current_version_id]
                )
            )
        ).scalars()
    }
    # The library's current version of each copied case, so the UI can say a newer one exists.
    # A retired (or hidden) library case has no entry: nothing to compare against.
    library_ids = {c.source_global_case_id for c in cases if c.source_global_case_id}
    library_current: dict[UUID, int] = {}
    if library_ids:
        library_current = {
            gid: n
            for gid, n in db.execute(
                select(GlobalTestCase.id, GlobalTestCaseVersion.version_number)
                .join(
                    GlobalTestCaseVersion,
                    GlobalTestCaseVersion.id == GlobalTestCase.current_version_id,
                )
                .where(GlobalTestCase.id.in_(library_ids), GlobalTestCase.status == "published")
            ).all()
        }
    return [
        RepoCaseSummary(
            id=c.id,
            display_id=c.display_id,
            title=c.title,
            priority=c.priority,
            status=c.status,  # type: ignore[arg-type]
            test_type=c.test_type,
            severity=c.severity,
            automation_status=c.automation_status,
            domain=_path(domains.get(c.repo_domain_id)),  # type: ignore[arg-type]
            product=_path(products.get(c.repo_product_id)),  # type: ignore[arg-type]
            module=_path(modules.get(c.repo_module_id)),  # type: ignore[arg-type]
            source_global_case_id=c.source_global_case_id,
            source_global_version=c.source_global_version,
            library_current_version=library_current.get(c.source_global_case_id)  # type: ignore[arg-type]
            if c.source_global_case_id
            else None,
            version_number=versions.get(c.current_version_id, 1),  # type: ignore[arg-type]
            row_version=c.row_version,
            created_at=c.created_at,
            archived_at=c.archived_at,
        )
        for c in cases
    ]


def _out(db: Session, tenant_id: UUID, case: TestCase) -> RepoCaseOut:
    # The tenant setting lives for one transaction; after a commit it must be set again
    # or row-level security hides every row from the reads below.
    set_tenant_context(db, str(tenant_id))
    summary = _summaries(db, tenant_id, [case])[0]
    version = tcs._get_current_version(db, case)
    source_display = None
    if case.source_global_case_id is not None:
        source_display = db.execute(
            select(GlobalTestCase.display_id).where(GlobalTestCase.id == case.source_global_case_id)
        ).scalar_one_or_none()
    return RepoCaseOut(
        **summary.model_dump(),
        description=version.description,
        preconditions=version.prerequisite,
        test_data=version.test_data,
        expected_result=version.expected_result,
        postconditions=version.postconditions,
        scenario_id=version.scenario_id,
        scenario_description=version.scenario_description,
        environment=case.environment,
        requirement_ref=case.requirement_ref,
        steps=tcs._steps_for_version(db, version.id),
        source_global_display_id=source_display,
    )


def assert_case_assigned(db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID) -> None:
    """404 (never 403) for a repository case that was not allocated to this user."""
    set_tenant_context(db, str(tenant_id))
    ok = db.execute(
        select(func.count()).select_from(
            assigned_case_ids(tenant_id, user_id)
            .where(TestAllocationItem.repo_case_id == case_id)
            .subquery()
        )
    ).scalar_one()
    if not ok:
        raise NotFoundError("Test case not found")


def get_case(db: Session, tenant_id: UUID, case_id: UUID) -> RepoCaseOut:
    set_tenant_context(db, str(tenant_id))  # the caller may just have committed
    return _out(db, tenant_id, _get_case(db, tenant_id, case_id))


def case_filter_stmt(
    db: Session,
    tenant_id: UUID,
    *,
    search: str | None = None,
    domain_id: UUID | None = None,
    product_id: UUID | None = None,
    module_id: UUID | None = None,
    unclassified: bool = False,
    status: str | None = None,
    priority: str | None = None,
    test_type: str | None = None,
    automation_status: str | None = None,
    source: str | None = None,
    archived: bool = False,
    assignee_id: UUID | None = None,
) -> Any:
    """The repository cases matching the list filters. Shared by the list and the export, so
    "export what I see" is exactly that."""
    stmt = select(TestCase).where(TestCase.tenant_id == tenant_id, TestCase.scope == "repository")
    # Archived cases are kept out of the normal list; `archived` shows only those.
    stmt = stmt.where(
        TestCase.archived_at.is_not(None) if archived else TestCase.archived_at.is_(None)
    )
    if assignee_id is not None:
        stmt = stmt.where(TestCase.id.in_(assigned_case_ids(tenant_id, assignee_id)))
    if unclassified:
        stmt = stmt.where(TestCase.repo_domain_id.is_(None))
    if domain_id is not None:
        stmt = stmt.where(TestCase.repo_domain_id == domain_id)
    if product_id is not None:  # a product includes its sub-products
        ids = _descendant_ids(db, RepoProduct, tenant_id, product_id)
        stmt = stmt.where(TestCase.repo_product_id.in_(ids))
    if module_id is not None:  # a module includes its submodules
        ids = _descendant_ids(db, RepoModule, tenant_id, module_id)
        stmt = stmt.where(TestCase.repo_module_id.in_(ids))
    if status:
        stmt = stmt.where(TestCase.status == status)
    if priority:
        stmt = stmt.where(TestCase.priority == priority)
    if test_type:
        stmt = stmt.where(TestCase.test_type == test_type)
    if automation_status:
        stmt = stmt.where(TestCase.automation_status == automation_status)
    if source == "global":
        stmt = stmt.where(TestCase.source_global_case_id.is_not(None))
    elif source == "own":
        stmt = stmt.where(TestCase.source_global_case_id.is_(None))
    if search and search.strip():
        like = tcs._like_pattern(search.strip())
        stmt = stmt.where(
            or_(
                TestCase.display_id.ilike(like, escape="\\"),
                TestCase.title.ilike(like, escape="\\"),
                TestCase.requirement_ref.ilike(like, escape="\\"),
            )
        )
    return stmt.execution_options(**_OPT)


def list_cases(
    db: Session,
    tenant_id: UUID,
    *,
    search: str | None,
    domain_id: UUID | None,
    product_id: UUID | None,
    module_id: UUID | None,
    unclassified: bool,
    status: str | None,
    priority: str | None,
    test_type: str | None,
    automation_status: str | None,
    source: str | None,
    archived: bool = False,
    assignee_id: UUID | None = None,
    sort: str,
    page: int,
    page_size: int,
) -> RepoCaseListResponse:
    order = _SORTS.get(sort)
    if order is None:
        raise ValidationAppError("Unknown sort")
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    page = max(page, 1)
    stmt = case_filter_stmt(
        db,
        tenant_id,
        search=search,
        domain_id=domain_id,
        product_id=product_id,
        module_id=module_id,
        unclassified=unclassified,
        status=status,
        priority=priority,
        test_type=test_type,
        automation_status=automation_status,
        source=source,
        archived=archived,
        assignee_id=assignee_id,
    )
    # The options go on the outer statement too: a subquery does not carry them.
    total = db.execute(
        select(func.count()).select_from(stmt.subquery()).execution_options(**_OPT)
    ).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(order, TestCase.id).offset((page - 1) * page_size).limit(page_size)
        )
        .scalars()
        .all()
    )
    return RepoCaseListResponse(
        items=_summaries(db, tenant_id, list(rows)), total=total, page=page, page_size=page_size
    )


def _validate_options(
    db: Session, tenant_id: UUID, *, priority, test_type, severity, current=None
) -> None:  # type: ignore[no-untyped-def]
    if priority is not None and (current is None or priority != current.priority):
        field_option_service.validate_code(db, tenant_id, "test_case_priority", priority)
    tcs._validate_option_fields(
        db,
        tenant_id,
        test_type=test_type,
        severity=severity,
        current_test_type=current.test_type if current else None,
        current_severity=current.severity if current else None,
    )


def insert_case(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    req: RepoCaseCreate,
    position: tuple[UUID | None, UUID | None, UUID | None],
    *,
    display: tuple[int, str] | None = None,
    audit_extra: dict[str, Any] | None = None,
) -> TestCase:
    """Adds one repository case and its first version in the caller's transaction (no
    commit, no option validation). `display` is a reserved (seq, id) pair; without it the
    next id is allocated. Shared by the API and the import."""
    domain_id, product_id, module_id = position
    seq, display_id = display or display_id_service.next_display_id(db, tenant_id, "test_case")
    case = TestCase(
        tenant_id=tenant_id,
        scope="repository",
        project_id=None,
        repo_domain_id=domain_id,
        repo_product_id=product_id,
        repo_module_id=module_id,
        title=req.title,
        priority=req.priority,
        status="draft",
        created_by=user_id,
        display_seq=seq,
        display_id=display_id,
        test_type=req.test_type,
        severity=req.severity,
        automation_status=req.automation_status or DEFAULT_AUTOMATION_STATUS,
        environment=req.environment,
        requirement_ref=req.requirement_ref,
    )
    db.add(case)
    db.flush()
    version = tcs._write_version(
        db,
        tenant_id,
        case,
        req.title,
        req.description or "",
        req.steps,
        user_id,
        req.scenario_id,
        req.scenario_description,
        req.preconditions,
        req.test_data,
        req.postconditions,
        req.expected_result,
    )
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.testcase.created",
        case.id,
        {
            "title": case.title,
            "display_id": case.display_id,
            "changes": audit_diff({}, tcs._case_snapshot(case, version, req.steps)),
            **(audit_extra or {}),
        },
    )
    return case


def create_case(db: Session, tenant_id: UUID, user_id: UUID, req: RepoCaseCreate) -> RepoCaseOut:
    _validate_options(
        db, tenant_id, priority=req.priority, test_type=req.test_type, severity=req.severity
    )
    position = resolve_position(
        db, tenant_id, req.repo_domain_id, req.repo_product_id, req.repo_module_id
    )
    case = insert_case(db, tenant_id, user_id, req, position)
    db.commit()
    return _out(db, tenant_id, case)


def update_case(
    db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID, req: RepoCaseUpdate
) -> RepoCaseOut:
    case = _get_case(db, tenant_id, case_id, lock=True)
    changes = req.model_dump(exclude_unset=True)
    check_row_version(case, changes.pop("expected_version", None), "test case")
    changes.pop("test_data_format", None)
    apply_update(db, tenant_id, user_id, case, changes, req.steps)
    db.commit()
    return _out(db, tenant_id, case)


def apply_update(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    case: TestCase,
    changes: dict[str, Any],
    steps: list[StepIn] | None,
    *,
    audit_extra: dict[str, Any] | None = None,
) -> bool:
    """Applies the sent fields to a locked case in the caller's transaction (no commit) with
    every rule of the API: not archived, no content change under review or when deprecated,
    a content change to an approved case is a new version and back to draft. Returns whether
    anything changed. Shared by the API and the import."""
    if case.archived_at is not None:
        raise ConflictError("This test case is archived. Restore it first.")
    position_keys = {"repo_domain_id", "repo_product_id", "repo_module_id"} & changes.keys()
    for key in ("title", "priority"):
        if key in changes and changes[key] is None:
            raise ValidationAppError(f"{key} cannot be empty", fields={key: "required"})

    current = tcs._get_current_version(db, case)
    current_steps = tcs._steps_for_version(db, current.id)
    before = tcs._case_snapshot(case, current, current_steps)
    before["position"] = (case.repo_domain_id, case.repo_product_id, case.repo_module_id)

    def pick(key: str, field: str, now: Any) -> Any:
        return changes[key] if key in changes else now

    new_title = pick("title", "title", current.title)
    new_description = pick("description", "description", current.description) or ""
    new_scenario_id = pick("scenario_id", "", current.scenario_id)
    new_scenario_description = pick("scenario_description", "", current.scenario_description)
    new_prerequisite = pick("preconditions", "", current.prerequisite)
    new_test_data = pick("test_data", "", current.test_data)
    new_postconditions = pick("postconditions", "", current.postconditions)
    new_expected = pick("expected_result", "", current.expected_result)
    new_steps: list[StepIn] = (
        steps
        if steps is not None
        else [
            StepIn(action=s.action, expected=s.expected, test_data=s.test_data)
            for s in current_steps
        ]
    )
    content_changed = (
        new_title != current.title
        or new_description != current.description
        or new_scenario_id != current.scenario_id
        or new_scenario_description != current.scenario_description
        or new_prerequisite != current.prerequisite
        or new_test_data != current.test_data
        or new_postconditions != current.postconditions
        or new_expected != current.expected_result
        or [(s.action, s.expected, s.test_data) for s in new_steps]
        != [(s.action, s.expected, s.test_data) for s in current_steps]
    )
    if content_changed and case.status == "deprecated":
        raise ConflictError(
            "This test case is deprecated, so its content can no longer change. "
            "Duplicate it to continue from a copy."
        )
    if content_changed and case.status == "ready_for_review":
        # A review belongs to the version that was submitted (ADR-165): changing it under the
        # reviewers would approve something they did not read.
        raise ConflictError(
            "This test case is under review, so its content cannot change. Withdraw the review "
            "first, edit it, then submit it again."
        )
    reverted = content_changed and case.status == "approved"

    _validate_options(
        db,
        tenant_id,
        priority=changes.get("priority"),
        test_type=changes.get("test_type"),
        severity=changes.get("severity"),
        current=case,
    )
    if position_keys:
        # The position is replaced as a set: whatever is not sent is cleared, so changing
        # the domain never leaves a product of the old one behind.
        case.repo_domain_id, case.repo_product_id, case.repo_module_id = resolve_position(
            db,
            tenant_id,
            changes.get("repo_domain_id"),
            changes.get("repo_product_id"),
            changes.get("repo_module_id"),
        )

    if content_changed and reverted:
        # An approved version is history (ADR-020): the change is a new version, and the
        # case goes back to draft for review.
        tcs._write_version(
            db,
            tenant_id,
            case,
            new_title,
            new_description,
            new_steps,
            user_id,
            new_scenario_id,
            new_scenario_description,
            new_prerequisite,
            new_test_data,
            new_postconditions,
            new_expected,
        )
        case.status = "draft"
    elif content_changed:
        current.title = new_title
        current.description = new_description
        current.scenario_id = new_scenario_id
        current.scenario_description = new_scenario_description
        current.prerequisite = new_prerequisite
        current.test_data = new_test_data
        current.postconditions = new_postconditions
        current.expected_result = new_expected
        if steps is not None:
            db.query(TestCaseVersionStep).filter(
                TestCaseVersionStep.test_case_version_id == current.id
            ).delete()
            db.flush()
            tcs._add_steps(db, tenant_id, current.id, new_steps)
    if "title" in changes:
        case.title = changes["title"]
    if "priority" in changes:
        case.priority = changes["priority"]
    for key in ("test_type", "severity", "environment", "requirement_ref"):
        if key in changes:
            setattr(case, key, changes[key])
    if "automation_status" in changes:
        case.automation_status = changes["automation_status"] or DEFAULT_AUTOMATION_STATUS

    after_version = tcs._get_current_version(db, case)
    after = tcs._case_snapshot(case, after_version, new_steps)
    after["position"] = (case.repo_domain_id, case.repo_product_id, case.repo_module_id)
    if content_changed or after != before:
        bump_row_version(case)
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.testcase.updated",
        case.id,
        {
            "reverted_to_draft": reverted,
            "fields": sorted(changes),
            "changes": audit_diff(before, after),
            **(audit_extra or {}),
        },
    )
    return content_changed or after != before


def _remove(db: Session, tenant_id: UUID, user_id: UUID, case: TestCase) -> None:
    if case.status == "ready_for_review":
        raise ConflictError("A review is in progress. Withdraw it before deleting.")
    case.deleted_at = datetime.now(UTC)
    case.deleted_by = user_id
    bump_row_version(case)
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.testcase.deleted",
        case.id,
        {"title": case.title, "display_id": case.display_id},
    )


def delete_case(db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID) -> None:
    case = _get_case(db, tenant_id, case_id, lock=True)
    _remove(db, tenant_id, user_id, case)
    db.commit()


def list_trash(db: Session, tenant_id: UUID, *, page: int, page_size: int) -> RepoTrashResponse:
    """ADR-186: the deleted repository cases, newest deletion first."""
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    page = max(page, 1)
    opt = {"include_repository": True, "include_deleted": True}
    where = (
        TestCase.tenant_id == tenant_id,
        TestCase.scope == "repository",
        TestCase.deleted_at.is_not(None),
    )
    total = db.execute(
        select(func.count()).select_from(TestCase).where(*where).execution_options(**opt)
    ).scalar_one()
    rows = (
        db.execute(
            select(TestCase)
            .where(*where)
            .order_by(TestCase.deleted_at.desc(), TestCase.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
            .execution_options(**opt)
        )
        .scalars()
        .all()
    )
    users = {}
    wanted = {c.deleted_by for c in rows if c.deleted_by}
    if wanted:
        users = {
            u.id: u.name
            for u in db.execute(
                select(User).where(User.tenant_id == tenant_id, User.id.in_(wanted))
            ).scalars()
        }
    modules = {}
    wanted = {c.repo_module_id for c in rows if c.repo_module_id}
    if wanted:
        modules = {
            m.id: m
            for m in db.execute(
                select(RepoModule).where(
                    RepoModule.tenant_id == tenant_id, RepoModule.id.in_(wanted)
                )
            ).scalars()
        }
    items = [
        RepoTrashItem(
            id=c.id,
            display_id=c.display_id,
            title=c.title,
            priority=c.priority,
            status=c.status,
            module=_path(modules.get(c.repo_module_id)),
            deleted_at=c.deleted_at,
            deleted_by_name=users.get(c.deleted_by),
        )
        for c in rows
    ]
    return RepoTrashResponse(items=items, total=total, page=page, page_size=page_size)


def undelete_case(db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID) -> None:
    """ADR-186: bring a deleted repository case back, as it was. A case whose domain, product or
    module has been deleted meanwhile returns to Unclassified."""
    opt = {"include_repository": True, "include_deleted": True}
    case = db.execute(
        select(TestCase)
        .where(
            TestCase.tenant_id == tenant_id,
            TestCase.id == case_id,
            TestCase.scope == "repository",
            TestCase.deleted_at.is_not(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True, **opt)
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Deleted test case not found")
    moved = False
    for column, model in (
        ("repo_module_id", RepoModule),
        ("repo_product_id", RepoProduct),
        ("repo_domain_id", RepoDomain),
    ):
        node_id = getattr(case, column)
        if node_id is None:
            continue
        node = db.execute(
            select(model).where(model.tenant_id == tenant_id, model.id == node_id)
        ).scalar_one_or_none()
        if node is None or node.deleted_at is not None:
            case.repo_domain_id = case.repo_product_id = case.repo_module_id = None
            moved = True
            break
    case.deleted_at = None
    case.deleted_by = None
    bump_row_version(case)
    _audit(
        db,
        tenant_id,
        user_id,
        "repository.testcase.undeleted",
        case.id,
        {"title": case.title, "display_id": case.display_id, "unclassified": moved},
    )
    db.commit()


def bulk(db: Session, tenant_id: UUID, user_id: UUID, req: RepoBulkRequest) -> RepoBulkResult:
    sent = req.model_fields_set
    position_sent = {"repo_domain_id", "repo_product_id", "repo_module_id"} & sent
    position: tuple[UUID | None, UUID | None, UUID | None] | None = None
    if req.action == "update":
        if req.priority is not None:
            field_option_service.validate_code(db, tenant_id, "test_case_priority", req.priority)
        if position_sent:
            position = resolve_position(
                db, tenant_id, req.repo_domain_id, req.repo_product_id, req.repo_module_id
            )
    items: list[RepoBulkItem] = []
    for case_id in dict.fromkeys(req.test_case_ids):  # each once, in order
        try:
            with db.begin_nested():
                case = _get_case(db, tenant_id, case_id, lock=True)
                if case.archived_at is not None:
                    raise ConflictError("This test case is archived. Restore it first.")
                if req.action == "delete":
                    _remove(db, tenant_id, user_id, case)
                else:
                    before = {
                        "priority": case.priority,
                        "position": (
                            case.repo_domain_id,
                            case.repo_product_id,
                            case.repo_module_id,
                        ),
                    }
                    if req.priority is not None:
                        case.priority = req.priority
                    if position is not None:
                        case.repo_domain_id, case.repo_product_id, case.repo_module_id = position
                    after = {
                        "priority": case.priority,
                        "position": (
                            case.repo_domain_id,
                            case.repo_product_id,
                            case.repo_module_id,
                        ),
                    }
                    if after != before:
                        bump_row_version(case)
                        _audit(
                            db,
                            tenant_id,
                            user_id,
                            "repository.testcase.updated",
                            case.id,
                            {
                                "bulk": True,
                                "fields": sorted(sent - {"action", "test_case_ids"}),
                                "changes": audit_diff(before, after),
                            },
                        )
            items.append(RepoBulkItem(test_case_id=case_id, ok=True))
        except AppError as exc:
            items.append(RepoBulkItem(test_case_id=case_id, ok=False, error=exc.message))
    db.commit()
    ok = sum(1 for i in items if i.ok)
    return RepoBulkResult(succeeded=ok, failed=len(items) - ok, items=items)


# --- copy from the global library -------------------------------------------------------------


def _find_or_create(
    db: Session, tenant_id: UUID, user_id: UUID, model: Any, where: list, make: dict
) -> Any:  # type: ignore[no-untyped-def]
    node = db.execute(
        select(model).where(
            _live(model, tenant_id), func.lower(model.name) == make["name"].lower(), *where
        )
    ).scalar_one_or_none()
    if node is not None:
        return node
    try:
        with db.begin_nested():
            node = model(tenant_id=tenant_id, created_by=user_id, **make)
            db.add(node)
            db.flush()
        return node
    except IntegrityError:  # created by a concurrent copy: use theirs
        return db.execute(
            select(model).where(
                _live(model, tenant_id), func.lower(model.name) == make["name"].lower(), *where
            )
        ).scalar_one()


def _split_path(value: str | None) -> list[str]:
    """'Gold/Platinum' -> ['Gold', 'Platinum']; blanks dropped."""
    return [part.strip() for part in (value or "").split("/") if part.strip()]


def ensure_position(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    *,
    domain: str | None,
    product: str | None = None,
    sub_product: str | None = None,
    module: str | None = None,
    submodule: str | None = None,
) -> tuple[UUID | None, UUID | None, UUID | None]:
    """The tenant's nodes for a text position, created when missing. `sub_product` and
    `submodule` may be paths ('Gold/Platinum') for deeper nesting; the case sits at the
    deepest product and module. A module with no product goes under a product called
    'General'. Without a domain there is no position. Shared by the copy from the library
    and the import."""
    domain_n = (domain or "").strip()
    if not domain_n:
        return None, None, None
    products = _split_path(product) + _split_path(sub_product)
    modules = _split_path(module) + _split_path(submodule)
    if modules and not products:
        products = ["General"]
    domain_node = _find_or_create(db, tenant_id, user_id, RepoDomain, [], {"name": domain_n})
    product_node: Any = None
    for name in products:
        parent_id = product_node.id if product_node else None
        product_node = _find_or_create(
            db,
            tenant_id,
            user_id,
            RepoProduct,
            [
                RepoProduct.domain_id == domain_node.id,
                RepoProduct.parent_id == parent_id
                if parent_id
                else RepoProduct.parent_id.is_(None),
            ],
            {"name": name, "domain_id": domain_node.id, "parent_id": parent_id},
        )
    module_node: Any = None
    for name in modules:
        parent_id = module_node.id if module_node else None
        module_node = _find_or_create(
            db,
            tenant_id,
            user_id,
            RepoModule,
            [
                RepoModule.product_id == product_node.id,
                RepoModule.parent_id == parent_id if parent_id else RepoModule.parent_id.is_(None),
            ],
            {"name": name, "product_id": product_node.id, "parent_id": parent_id},
        )
    return (
        domain_node.id,
        product_node.id if product_node else None,
        module_node.id if module_node else None,
    )


def lookup_position(
    db: Session,
    tenant_id: UUID,
    *,
    domain: str | None,
    product: str | None = None,
    sub_product: str | None = None,
    module: str | None = None,
    submodule: str | None = None,
) -> tuple[tuple[UUID | None, UUID | None, UUID | None], list[str]]:
    """What `ensure_position` would find, without creating anything: the ids that exist (None
    from the first missing node down) and the paths that would be created."""
    domain_n = (domain or "").strip()
    if not domain_n:
        return (None, None, None), []
    products = _split_path(product) + _split_path(sub_product)
    modules = _split_path(module) + _split_path(submodule)
    if modules and not products:
        products = ["General"]
    missing: list[str] = []

    def find(model: Any, where: list, name: str) -> Any:
        return db.execute(
            select(model).where(
                _live(model, tenant_id), func.lower(model.name) == name.lower(), *where
            )
        ).scalar_one_or_none()

    domain_node: Any = find(RepoDomain, [], domain_n)
    if domain_node is None:
        missing.append(domain_n)
    path = domain_n
    product_node: Any = None
    known = domain_node is not None
    for name in products:
        path = f"{path} > {name}"
        found: Any = None
        if known:
            parent_id = product_node.id if product_node else None
            found = find(
                RepoProduct,
                [
                    RepoProduct.domain_id == domain_node.id,
                    RepoProduct.parent_id == parent_id
                    if parent_id
                    else RepoProduct.parent_id.is_(None),
                ],
                name,
            )
        if found is None:
            missing.append(path)
            known = False
        product_node = found
    module_node: Any = None
    mknown = known
    for name in modules:
        path = f"{path} > {name}"
        found = None
        if mknown:
            parent_id = module_node.id if module_node else None
            found = find(
                RepoModule,
                [
                    RepoModule.product_id == product_node.id,
                    RepoModule.parent_id == parent_id
                    if parent_id
                    else RepoModule.parent_id.is_(None),
                ],
                name,
            )
        if found is None:
            missing.append(path)
            mknown = False
        module_node = found
    ids = (
        domain_node.id if domain_node else None,
        product_node.id if product_node else None,
        module_node.id if module_node else None,
    )
    return ids, missing


def _position_from_global(
    db: Session, tenant_id: UUID, user_id: UUID, g: GlobalTestCase
) -> tuple[UUID, UUID | None, UUID | None]:
    """The tenant's own nodes for the library's text position (domain is always set)."""
    domain_id, product_id, module_id = ensure_position(
        db,
        tenant_id,
        user_id,
        domain=g.domain,
        product=g.product,
        sub_product=g.sub_product,
        module=g.module,
        submodule=g.submodule,
    )
    assert domain_id is not None
    return domain_id, product_id, module_id


def copy_from_global(
    db: Session, tenant_id: UUID, user_id: UUID, req: CopyFromGlobalRequest
) -> CopyFromGlobalResult:
    """Each library case becomes an independent repository case (a draft) that remembers its
    source and version. The library is never changed. Reading it is limited by row-level
    security to published cases; the plan entitlement is checked first."""
    plan_limits.require_global_library(db, tenant_id)
    items: list[CopyItem] = []
    for global_id in dict.fromkeys(req.global_case_ids):
        row = db.execute(
            select(GlobalTestCase, GlobalTestCaseVersion)
            .join(
                GlobalTestCaseVersion, GlobalTestCaseVersion.id == GlobalTestCase.current_version_id
            )
            .where(GlobalTestCase.id == global_id, GlobalTestCase.status == "published")
        ).first()
        if row is None:
            items.append(CopyItem(global_case_id=global_id, result="unavailable"))
            continue
        g, v = row
        if not req.copy_again:
            existing = db.execute(
                select(TestCase)
                .where(
                    TestCase.tenant_id == tenant_id,
                    TestCase.scope == "repository",
                    TestCase.source_global_case_id == g.id,
                )
                .order_by(TestCase.created_at)
                .limit(1)
                .execution_options(**_OPT)
            ).scalar_one_or_none()
            if existing is not None:
                items.append(
                    CopyItem(
                        global_case_id=g.id,
                        result="already_copied",
                        test_case_id=existing.id,
                        display_id=existing.display_id,
                    )
                )
                continue
        steps = [
            StepIn(action=s.action, expected=s.expected, test_data=s.test_data)
            for s in db.execute(
                select(GlobalStep)
                .where(GlobalStep.global_version_id == v.id)
                .order_by(GlobalStep.step_number)
            ).scalars()
        ]
        with db.begin_nested():
            domain_id, product_id, module_id = _position_from_global(db, tenant_id, user_id, g)
            seq, display_id = display_id_service.next_display_id(db, tenant_id, "test_case")
            case = TestCase(
                tenant_id=tenant_id,
                scope="repository",
                project_id=None,
                repo_domain_id=domain_id,
                repo_product_id=product_id,
                repo_module_id=module_id,
                source_global_case_id=g.id,
                source_global_version=v.version_number,
                title=v.title,
                priority=v.priority,
                status="draft",
                created_by=user_id,
                display_seq=seq,
                display_id=display_id,
                test_type=v.test_type,
                severity=v.severity,
                automation_status=v.automation_status or DEFAULT_AUTOMATION_STATUS,
                environment=v.environment,
                requirement_ref=v.requirement_ref,
            )
            db.add(case)
            db.flush()
            tcs._write_version(
                db,
                tenant_id,
                case,
                v.title,
                v.description,
                steps,
                user_id,
                v.scenario_id,
                v.scenario_description,
                v.prerequisite,
                v.test_data,
                v.postconditions,
                v.expected_result,
            )
            _audit(
                db,
                tenant_id,
                user_id,
                "repository.testcase.copied_from_global",
                case.id,
                {
                    "display_id": case.display_id,
                    "global_display_id": g.display_id,
                    "global_version": v.version_number,
                },
            )
        items.append(
            CopyItem(
                global_case_id=g.id,
                result="copied",
                test_case_id=case.id,
                display_id=case.display_id,
            )
        )
    db.commit()
    copied = sum(1 for i in items if i.result == "copied")
    return CopyFromGlobalResult(copied=copied, skipped=len(items) - copied, items=items)
