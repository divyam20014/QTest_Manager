"""A test case's history and versions, and comparing two versions."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.errors import (
    NotFoundError,
)
from app.core.pagination import DEFAULT_LIST_CAP
from app.models.audit import AuditLog
from app.models.identity import User
from app.models.test_case import TestCaseVersion
from app.schemas.test_case import (
    StepDiff,
    TestCaseHistoryEntryOut,
    TestCaseVersionOut,
    VersionCompareOut,
)
from app.services.test_case_service.common import (
    _authorize_case_access,
    _get_test_case_or_404,
    _steps_for_version,
)


def get_test_case_history(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    test_case_id: UUID,
    limit: int = DEFAULT_LIST_CAP,
) -> list[TestCaseHistoryEntryOut]:
    """Per-entity activity timeline (PV-9.3), reusing the existing
    hash-chained audit_logs table filtered by entity -- mirrors
    defect_service.get_defect_history. Distinct from Version History
    (TestCaseVersion): this covers all audited activity (status changes,
    comments, attachments, AI generation) not just content edits."""
    case = _get_test_case_or_404(
        db, tenant_id, test_case_id, include_deleted=True, role_code=role_code
    )
    _authorize_case_access(db, tenant_id, role_code, user_id, case)
    set_tenant_context(db, str(tenant_id))

    rows = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(
            AuditLog.tenant_id == tenant_id,
            AuditLog.entity_type == "test_case",
            AuditLog.entity_id == test_case_id,
        )
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    ).all()
    rows = list(reversed(rows))  # newest `limit` events, shown oldest first as before
    return [
        TestCaseHistoryEntryOut(
            id=log.id,
            action=log.action,
            user_id=log.user_id,
            user_name=user_name,
            event_metadata=log.event_metadata or {},
            created_at=log.created_at,
        )
        for log, user_name in rows
    ]


def list_versions(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, test_case_id: UUID
) -> list[TestCaseVersionOut]:
    case = _get_test_case_or_404(db, tenant_id, test_case_id)
    _authorize_case_access(db, tenant_id, role_code, user_id, case)
    set_tenant_context(db, str(tenant_id))
    return versions_out(db, test_case_id)


def versions_out(db: Session, test_case_id: UUID) -> list[TestCaseVersionOut]:
    """Every version of a case, oldest first. Shared with the repository (ADR-165); the
    caller has already authorised access to the case."""
    versions = db.execute(
        select(TestCaseVersion)
        .where(TestCaseVersion.test_case_id == test_case_id)
        .order_by(TestCaseVersion.version_number)
    ).scalars()
    return [
        TestCaseVersionOut(
            version_number=v.version_number,
            title=v.title,
            description=v.description,
            scenario_id=v.scenario_id,
            scenario_description=v.scenario_description,
            prerequisite=v.prerequisite,
            preconditions=v.prerequisite,
            test_data=v.test_data,
            postconditions=v.postconditions,
            expected_result=v.expected_result,
            approved_by=v.approved_by,
            approved_at=v.approved_at,
            created_by=v.created_by,
            created_at=v.created_at,
            steps=_steps_for_version(db, v.id),
        )
        for v in versions
    ]


def _get_version_by_number(db: Session, test_case_id: UUID, version_number: int) -> TestCaseVersion:
    version = db.execute(
        select(TestCaseVersion).where(
            TestCaseVersion.test_case_id == test_case_id,
            TestCaseVersion.version_number == version_number,
        )
    ).scalar_one_or_none()
    if version is None:
        raise NotFoundError(f"Version {version_number} not found")
    return version


def compare_versions(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    test_case_id: UUID,
    from_version: int,
    to_version: int,
) -> VersionCompareOut:
    case = _get_test_case_or_404(db, tenant_id, test_case_id)
    _authorize_case_access(db, tenant_id, role_code, user_id, case)
    set_tenant_context(db, str(tenant_id))
    return compare_versions_core(db, test_case_id, from_version, to_version)


def compare_versions_core(
    db: Session, test_case_id: UUID, from_version: int, to_version: int
) -> VersionCompareOut:
    """The diff between two versions of one case. Shared with the repository (ADR-165); the
    caller has already authorised access to the case."""
    old = _get_version_by_number(db, test_case_id, from_version)
    new = _get_version_by_number(db, test_case_id, to_version)
    old_steps = {s.step_number: s for s in _steps_for_version(db, old.id)}
    new_steps = {s.step_number: s for s in _steps_for_version(db, new.id)}

    diffs: list[StepDiff] = []
    for step_number in sorted(set(old_steps) | set(new_steps)):
        old_step = old_steps.get(step_number)
        new_step = new_steps.get(step_number)
        if old_step is not None and new_step is None:
            diffs.append(
                StepDiff(
                    step_number=step_number,
                    change="removed",
                    old_action=old_step.action,
                    old_expected=old_step.expected,
                )
            )
        elif old_step is None and new_step is not None:
            diffs.append(
                StepDiff(
                    step_number=step_number,
                    change="added",
                    new_action=new_step.action,
                    new_expected=new_step.expected,
                )
            )
        elif old_step is not None and new_step is not None:
            changed = old_step.action != new_step.action or old_step.expected != new_step.expected
            diffs.append(
                StepDiff(
                    step_number=step_number,
                    change="modified" if changed else "unchanged",
                    old_action=old_step.action,
                    old_expected=old_step.expected,
                    new_action=new_step.action,
                    new_expected=new_step.expected,
                )
            )

    return VersionCompareOut(
        from_version=from_version,
        to_version=to_version,
        title_changed=old.title != new.title,
        old_title=old.title,
        new_title=new.title,
        description_changed=old.description != new.description,
        old_description=old.description,
        new_description=new.description,
        steps=diffs,
    )
