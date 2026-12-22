"""Requirement <-> defect traceability, in both directions.

There is no direct link between a requirement and a defect. Both are tied to a test case:
a requirement is covered by test cases, and a defect is raised against a test case (its own
test case, or a case it was linked to). So a defect "threatens" the requirements covered by
its test cases, and a requirement "has" the defects found through its test cases.
"""

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.field_standards import OPEN_DEFECT_STATUSES
from app.models.defect import Defect, DefectLink
from app.models.requirement import Requirement, RequirementTestCaseLink
from app.schemas.traceability import DefectRefOut, RequirementRefOut
from app.services import defect_service, requirement_service


def requirements_for_defect(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, defect_id: UUID
) -> list[RequirementRefOut]:
    """The requirements covered by the defect's test case and by any test case linked to it.
    Needs the same access as reading the defect, and stays inside the defect's project."""
    defect = defect_service.get_defect(db, tenant_id, role_code, user_id, defect_id)
    set_tenant_context(db, str(tenant_id))
    case_ids = {
        link_id
        for link_id in db.execute(
            select(DefectLink.linkable_id).where(
                DefectLink.defect_id == defect.id, DefectLink.linkable_type == "test_case"
            )
        ).scalars()
    }
    if defect.test_case_id is not None:
        case_ids.add(defect.test_case_id)
    if not case_ids:
        return []
    rows = db.execute(
        select(Requirement)
        .join(RequirementTestCaseLink, RequirementTestCaseLink.requirement_id == Requirement.id)
        .where(
            RequirementTestCaseLink.test_case_id.in_(case_ids),
            Requirement.project_id == defect.project_id,
        )
        .distinct()
        .order_by(Requirement.display_id, Requirement.title)
    ).scalars()
    return [
        RequirementRefOut(
            id=r.id,
            project_id=r.project_id,
            display_id=r.display_id,
            title=r.title,
            status=r.status,
        )
        for r in rows
    ]


def defects_for_requirement(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, requirement_id: UUID
) -> list[DefectRefOut]:
    """The defects raised against, or linked to, a test case that covers the requirement.
    Needs the same access as reading the requirement, and stays inside its project."""
    requirement = requirement_service.get_requirement(
        db, tenant_id, role_code, user_id, requirement_id
    )
    set_tenant_context(db, str(tenant_id))
    case_ids = list(
        db.execute(
            select(RequirementTestCaseLink.test_case_id).where(
                RequirementTestCaseLink.requirement_id == requirement.id
            )
        ).scalars()
    )
    if not case_ids:
        return []
    linked_defect_ids = select(DefectLink.defect_id).where(
        DefectLink.linkable_type == "test_case", DefectLink.linkable_id.in_(case_ids)
    )
    rows = db.execute(
        select(Defect)
        .where(
            Defect.project_id == requirement.project_id,
            or_(Defect.test_case_id.in_(case_ids), Defect.id.in_(linked_defect_ids)),
        )
        .order_by(Defect.created_at.desc())
    ).scalars()
    return [
        DefectRefOut(
            id=d.id,
            project_id=d.project_id,
            display_id=d.display_id,
            title=d.title,
            status=d.status,
            severity=d.severity,
            priority=d.priority,
            is_open=d.status in OPEN_DEFECT_STATUSES,
        )
        for d in rows
    ]
