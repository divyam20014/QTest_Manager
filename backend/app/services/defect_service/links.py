"""Links between defects and test cases."""

from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import NotFoundError, ValidationAppError
from app.models.defect import Defect, DefectLink
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.identity import User
from app.models.test_case import TestCase
from app.schemas.defect import (
    DefectLinkCreateRequest,
    DefectStatus,
    LinkedDefectForCaseOut,
    LinkedTestCaseOut,
)
from app.services import (
    lookups,
    test_case_service,
    tester_visibility,
)
from app.services.defect_service.access import (
    _get_defect_or_404,
    _get_project_or_404,
    _require_project_access,
    get_defect,
)
from app.services.defect_service.listing import DefectFilters, _defects_query

# --- links ------------------------------------------------------------------------------


def insert_link(
    db: Session,
    tenant_id: UUID,
    defect_id: UUID,
    linkable_type: str,
    linkable_id: UUID,
    link_type: str = "relates_to",
) -> tuple[DefectLink, bool]:
    """Idempotent: returns (link, created)."""
    existing = (
        db.execute(
            select(DefectLink).where(
                DefectLink.defect_id == defect_id,
                DefectLink.linkable_type == linkable_type,
                DefectLink.linkable_id == linkable_id,
                DefectLink.link_type == link_type,
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return existing, False
    link = DefectLink(
        tenant_id=tenant_id,
        defect_id=defect_id,
        linkable_type=linkable_type,
        linkable_id=linkable_id,
        link_type=link_type,
    )
    db.add(link)
    db.flush()
    return link, True


def _get_case_for_link(
    db: Session, tenant_id: UUID, defect: Defect, test_case_id: UUID
) -> TestCase:
    case_ = db.execute(
        select(TestCase).where(TestCase.tenant_id == tenant_id, TestCase.id == test_case_id)
    ).scalar_one_or_none()
    if case_ is None:
        raise NotFoundError("Test case not found")
    if case_.project_id != defect.project_id:
        raise ValidationAppError(
            "The test case must belong to the defect's project",
            fields={"test_case_id": "Test case belongs to a different project"},
        )
    return case_


def case_ids_of_defect(db: Session, defect: Defect) -> list[UUID]:
    """The unified set of test cases of a defect: the primary FK, then link rows."""
    ids: list[UUID] = [defect.test_case_id] if defect.test_case_id else []
    for linkable_id in db.execute(
        select(DefectLink.linkable_id)
        .where(DefectLink.defect_id == defect.id, DefectLink.linkable_type == "test_case")
        .order_by(DefectLink.created_at)
    ).scalars():
        if linkable_id not in ids:
            ids.append(linkable_id)
    return ids


def _case_label_list(db: Session, case_ids: list[UUID]) -> str:
    labels = lookups.value_map(db, TestCase.id, TestCase.display_id, case_ids, include_deleted=True)
    return ", ".join(labels.get(c) or str(c) for c in case_ids)


def link_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    test_case_id: UUID,
) -> tuple[Defect, bool]:
    """`POST /defects/{id}/test-cases/{test_case_id}`: one API over both link models
    (the primary `defects.test_case_id` and `defect_links` rows). The target must exist
    in the tenant, not be soft-deleted, and belong to the defect's project. Idempotent:
    an existing link (either model) returns `created=False`. Audited (before / after)."""
    defect = _get_defect_or_404(db, tenant_id, defect_id)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    case_ = _get_case_for_link(db, tenant_id, defect, test_case_id)
    before = case_ids_of_defect(db, defect)
    if case_.id in before:
        return defect, False
    insert_link(db, tenant_id, defect.id, "test_case", case_.id)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.link_added",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "linkable_type": "test_case",
            "linkable_id": str(case_.id),
            "link_type": "relates_to",
            "test_case_display_id": case_.display_id,
            "changes": {
                "linked_test_cases": {
                    "from": _case_label_list(db, before),
                    "to": _case_label_list(db, before + [case_.id]),
                }
            },
        },
    )
    db.commit()
    return defect, True


def unlink_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    test_case_id: UUID,
) -> Defect:
    """`DELETE /defects/{id}/test-cases/{test_case_id}`: removes the link from both
    models (clearing the primary FK when it is that case). Idempotent; audited."""
    defect = _get_defect_or_404(db, tenant_id, defect_id)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    before = case_ids_of_defect(db, defect)
    if test_case_id not in before:
        return defect
    for link in (
        db.execute(
            select(DefectLink).where(
                DefectLink.defect_id == defect.id,
                DefectLink.linkable_type == "test_case",
                DefectLink.linkable_id == test_case_id,
            )
        )
        .scalars()
        .all()
    ):
        db.delete(link)
    if defect.test_case_id == test_case_id:
        defect.test_case_id = None
        defect.test_case_version_id = None
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.link_removed",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "linkable_type": "test_case",
            "linkable_id": str(test_case_id),
            "changes": {
                "linked_test_cases": {
                    "from": _case_label_list(db, before),
                    "to": _case_label_list(db, [c for c in before if c != test_case_id]),
                }
            },
        },
    )
    db.commit()
    return defect


def add_link(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    req: DefectLinkCreateRequest,
) -> Defect:
    """Generic link (execution step, defect, test case, run case). The target must exist
    in the tenant and project; a test case goes through `link_test_case`; idempotent."""
    if req.linkable_type == "test_case":
        defect, _created = link_test_case(
            db, tenant_id, role_code, actor_user_id, defect_id, req.linkable_id
        )
        return defect
    defect = _get_defect_or_404(db, tenant_id, defect_id)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)

    target_project: UUID | None
    if req.linkable_type == "defect":
        if req.linkable_id == defect.id:
            raise ValidationAppError(
                "A defect cannot be linked to itself",
                fields={"linkable_id": "A defect cannot be linked to itself"},
            )
        target_project = db.execute(
            select(Defect.project_id).where(
                Defect.tenant_id == tenant_id, Defect.id == req.linkable_id
            )
        ).scalar_one_or_none()
    elif req.linkable_type == "execution_step":
        target_project = db.execute(
            select(TestRun.project_id)
            .join(TestRunCase, TestRunCase.test_run_id == TestRun.id)
            .join(ExecutionStep, ExecutionStep.test_run_case_id == TestRunCase.id)
            .where(ExecutionStep.tenant_id == tenant_id, ExecutionStep.id == req.linkable_id)
        ).scalar_one_or_none()
    else:  # test_run_case
        target_project = db.execute(
            select(TestRun.project_id)
            .join(TestRunCase, TestRunCase.test_run_id == TestRun.id)
            .where(TestRunCase.tenant_id == tenant_id, TestRunCase.id == req.linkable_id)
        ).scalar_one_or_none()
    if target_project is None:
        raise NotFoundError(f"Link target ({req.linkable_type}) not found")
    if target_project != defect.project_id:
        raise ValidationAppError(
            "The link target must belong to the defect's project",
            fields={"linkable_id": "Target belongs to a different project"},
        )

    _link, created = insert_link(
        db, tenant_id, defect_id, req.linkable_type, req.linkable_id, req.link_type
    )
    if created:
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=actor_user_id,
            action="defect.link_added",
            entity_type="defect",
            entity_id=defect.id,
            metadata={
                "linkable_type": req.linkable_type,
                "linkable_id": str(req.linkable_id),
                "link_type": req.link_type,
                "changes": {
                    "links": {"from": None, "to": f"{req.linkable_type}:{req.linkable_id}"}
                },
            },
        )
    db.commit()
    return defect


def remove_link(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    link_id: UUID,
) -> Defect:
    """Removes one `defect_links` row (any type); idempotent; audited."""
    defect = _get_defect_or_404(db, tenant_id, defect_id)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    link = db.execute(
        select(DefectLink).where(DefectLink.id == link_id, DefectLink.defect_id == defect.id)
    ).scalar_one_or_none()
    if link is None:
        return defect
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.link_removed",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "linkable_type": link.linkable_type,
            "linkable_id": str(link.linkable_id),
            "link_type": link.link_type,
            "changes": {"links": {"from": f"{link.linkable_type}:{link.linkable_id}", "to": None}},
        },
    )
    db.delete(link)
    db.commit()
    return defect


def _link_rows(
    db: Session, defects: list[Defect]
) -> dict[UUID, list[tuple[UUID, bool, datetime | None]]]:
    """{defect id: [(test case id, is_primary, linked_at)]} over both link models."""
    out: dict[UUID, list[tuple[UUID, bool, datetime | None]]] = {d.id: [] for d in defects}
    for d in defects:
        if d.test_case_id is not None:
            out[d.id].append((d.test_case_id, True, d.created_at))
    for defect_id, case_id, created in db.execute(
        select(DefectLink.defect_id, DefectLink.linkable_id, DefectLink.created_at)
        .where(DefectLink.defect_id.in_(list(out)), DefectLink.linkable_type == "test_case")
        .order_by(DefectLink.created_at)
    ):
        if all(c != case_id for c, _p, _t in out[defect_id]):
            out[defect_id].append((case_id, False, created))
    return out


def _linked_cases_compact(
    db: Session, defects: list[Defect]
) -> dict[UUID, list[LinkedTestCaseOut]]:
    rows = _link_rows(db, defects)
    case_ids = {c for items in rows.values() for c, _p, _t in items}
    cases = (
        {
            c.id: c
            for c in db.execute(
                select(TestCase.id, TestCase.display_id, TestCase.title).where(
                    TestCase.id.in_(case_ids)
                )
            )
        }
        if case_ids
        else {}
    )
    return {
        defect_id: [
            LinkedTestCaseOut(
                id=cid,
                display_id=cases[cid].display_id,
                title=cases[cid].title,
                is_primary=primary,
                linked_at=linked_at,
            )
            for cid, primary, linked_at in items
            if cid in cases
        ]
        for defect_id, items in rows.items()
    }


def list_defect_test_cases(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, defect_id: UUID
) -> list[LinkedTestCaseOut]:
    """`GET /defects/{id}/test-cases`: the linked cases (either link model) with module
    path, latest execution status / date / tester, its run and the run case the defect
    was raised from. A scoped Tester only sees cases assigned to them (ADR-093)."""
    defect = get_defect(db, tenant_id, role_code, user_id, defect_id)
    set_tenant_context(db, str(tenant_id))
    rows = _link_rows(db, [defect])[defect.id]
    case_ids = [c for c, _p, _t in rows]
    if not case_ids:
        return []
    query = select(TestCase).where(TestCase.tenant_id == tenant_id, TestCase.id.in_(case_ids))
    query = tester_visibility.scope_case_query(db, tenant_id, role_code, user_id, query)
    cases = {c.id: c for c in db.execute(query).scalars()}
    paths = test_case_service._module_paths(
        db, {c.module_id for c in cases.values() if c.module_id is not None}
    )
    latest = {
        r.test_case_id: r
        for r in db.execute(test_case_service._latest_exec_select(tenant_id, list(cases))).all()
    }
    run_case_ids = {r.run_case_id for r in latest.values()}
    run_info = (
        {
            r.id: r
            for r in db.execute(
                select(TestRunCase.id, TestRunCase.test_run_id, TestRun.name)
                .join(TestRun, TestRun.id == TestRunCase.test_run_id)
                .where(TestRunCase.id.in_(run_case_ids))
                .execution_options(include_deleted=True)
            )
        }
        if run_case_ids
        else {}
    )
    origin_case_id = None
    if defect.test_run_case_id is not None:
        origin_case_id = db.execute(
            select(TestRunCase.test_case_id).where(TestRunCase.id == defect.test_run_case_id)
        ).scalar_one_or_none()
    names = lookups.value_map(db, User.id, User.name, (r.executed_by for r in latest.values()))
    out: list[LinkedTestCaseOut] = []
    for cid, primary, linked_at in rows:
        case_ = cases.get(cid)
        if case_ is None:
            continue
        run = latest.get(cid)
        info = run_info.get(run.run_case_id) if run else None
        leaf, path = paths.get(case_.module_id, (None, None))  # type: ignore[arg-type]
        out.append(
            LinkedTestCaseOut(
                id=cid,
                display_id=case_.display_id,
                title=case_.title,
                module_name=leaf,
                module_path=path,
                is_primary=primary,
                latest_execution_status=test_case_service.execution_status_label(
                    run.status if run else None
                ),
                latest_execution_at=run.executed_at if run else None,
                latest_executed_by=run.executed_by if run else None,
                latest_executed_by_name=names.get(run.executed_by) if run else None,
                test_run_id=info.test_run_id if info else None,
                test_run_name=info.name if info else None,
                test_run_case_id=run.run_case_id if run else None,
                raised_from_run_case_id=(
                    defect.test_run_case_id if origin_case_id == cid else None
                ),
                linked_at=linked_at,
            )
        )
    return out


def list_defects_for_test_case(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, test_case_id: UUID
) -> list[LinkedDefectForCaseOut]:
    """`GET /test-cases/{id}/defects`: the defects of a case from the same unified source
    (primary FK or link row), newest first."""
    test_case_service.get_test_case(db, tenant_id, role_code, user_id, test_case_id)
    set_tenant_context(db, str(tenant_id))
    f = DefectFilters(test_case_id=test_case_id)
    query = _defects_query(db, tenant_id, role_code, user_id, f).order_by(
        Defect.created_at.desc(), Defect.id
    )
    defects = list(db.execute(query).scalars())
    names = lookups.value_map(db, User.id, User.name, (d.assigned_to for d in defects))
    return [
        LinkedDefectForCaseOut(
            id=d.id,
            display_id=d.display_id,
            title=d.title,
            status=cast(DefectStatus, d.status),
            severity=d.severity,
            priority=d.priority,
            assigned_to=d.assigned_to,
            assigned_to_name=names.get(d.assigned_to),
        )
        for d in defects
    ]
