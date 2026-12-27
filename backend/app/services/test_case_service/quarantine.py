"""Quarantining and releasing flaky test cases."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import (
    ConflictError,
)
from app.models.test_case import TestCase
from app.services.test_case_service.common import (
    _authorize_case_access,
    _get_test_case_or_404,
)


def _set_quarantine(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    *,
    reason: str | None,
) -> TestCase:
    case = _get_test_case_or_404(db, tenant_id, test_case_id)
    _authorize_case_access(db, tenant_id, role_code, actor_user_id, case)
    if reason is not None:
        if case.quarantined:
            raise ConflictError("Test case is already quarantined")
        case.quarantined = True
        case.quarantine_reason = reason
        case.quarantined_by = actor_user_id
        case.quarantined_at = datetime.now(UTC)
        action, meta = "testcase.quarantined", {"reason_length": len(reason)}
    else:
        if not case.quarantined:
            raise ConflictError("Test case is not quarantined")
        case.quarantined = False
        case.quarantine_reason = None
        case.quarantined_by = None
        case.quarantined_at = None
        action, meta = "testcase.unquarantined", {}
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action=action,
        entity_type="test_case",
        entity_id=case.id,
        metadata=meta,
    )
    db.commit()
    return case


def quarantine_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    reason: str,
) -> TestCase:
    """ADR-097: manual only; caller already holds testcase.approve."""
    return _set_quarantine(
        db, tenant_id, role_code, actor_user_id, test_case_id, reason=reason.strip()
    )


def unquarantine_test_case(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, test_case_id: UUID
) -> TestCase:
    return _set_quarantine(db, tenant_id, role_code, actor_user_id, test_case_id, reason=None)
