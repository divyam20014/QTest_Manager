"""Submitting for review, approving, requesting changes and deprecating, with notifications."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import bump_row_version, check_row_version
from app.core.db import set_tenant_context
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.models.identity import User
from app.models.test_case import TestCase
from app.services import (
    notification_service,
)
from app.services.test_case_service.common import (
    _authorize_case_access,
    _get_current_version,
    _get_test_case_or_404,
    _steps_for_version,
)
from app.services.test_case_service.write import (
    missing_for_review,
)


def _notify_reviewer(
    db: Session, tenant_id: UUID, actor_user_id: UUID, reviewer_id: UUID, case: TestCase
) -> None:
    reviewer = db.execute(select(User).where(User.id == reviewer_id)).scalar_one_or_none()
    if reviewer is None:
        return
    notification_service.notify(
        db,
        tenant_id,
        actor_user_id,
        reviewer_id,
        reviewer.email,
        "review_requested",
        "A test case needs your review",
        f'"{case.title}" was submitted for your review.',
        "test_case",
        case.id,
    )


def _notify_author_of_decision(
    db: Session, tenant_id: UUID, actor_user_id: UUID, case: TestCase, decision: str
) -> None:
    notification_service.notify(
        db,
        tenant_id,
        actor_user_id,
        case.created_by,
        None,
        "review_decided",
        "Your test case review is complete",
        f'"{case.title}" was {decision}.',
        "test_case",
        case.id,
    )


def submit_for_review(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    reviewer_id: UUID | None = None,
) -> TestCase:
    case = _get_test_case_or_404(db, tenant_id, test_case_id, for_update=True)
    _authorize_case_access(db, tenant_id, role_code, actor_user_id, case)

    if case.status != "draft":
        raise ConflictError(f"Cannot submit for review from status '{case.status}'")

    version = _get_current_version(db, case)
    missing = missing_for_review(case, version, len(_steps_for_version(db, version.id)))
    if missing:
        raise ValidationAppError("Required fields missing: " + ", ".join(missing), fields=missing)

    if reviewer_id is not None:
        reviewer = db.execute(
            select(User).where(User.tenant_id == tenant_id, User.id == reviewer_id)
        ).scalar_one_or_none()
        if reviewer is None:
            raise NotFoundError("Reviewer not found")

    case.status = "ready_for_review"
    case.reviewer_id = reviewer_id
    bump_row_version(case)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.submitted_for_review",
        entity_type="test_case",
        entity_id=case.id,
        metadata={"reviewer_id": str(reviewer_id) if reviewer_id else None},
    )
    if reviewer_id is not None:
        _notify_reviewer(db, tenant_id, actor_user_id, reviewer_id, case)
    db.commit()
    return case


def _authorize_reviewer(case: TestCase, role_code: str, actor_user_id: UUID) -> None:
    """When a specific reviewer was named, only they (or an Admin) may
    decide; otherwise anyone holding testcase.approve (enforced by the
    route dependency) may act, preserving today's behavior."""
    if case.reviewer_id is not None and case.reviewer_id != actor_user_id and role_code != "admin":
        raise ForbiddenError("Only the assigned reviewer may act on this review")


def approve_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    expected_version: int | None = None,
) -> TestCase:
    """Caller must already hold testcase.approve (manager/admin only)."""
    case = _get_test_case_or_404(db, tenant_id, test_case_id, for_update=True)
    check_row_version(case, expected_version, "test case")

    if case.status != "ready_for_review":
        raise ConflictError(f"Cannot approve from status '{case.status}'")
    _authorize_reviewer(case, role_code, actor_user_id)
    # Maker-checker, like the defect rule "whoever marked it Fixed cannot verify it": the author
    # of a test case cannot approve it. An Admin is excepted so a one-person tenant is not stuck.
    if case.created_by == actor_user_id and role_code != "admin":
        raise ForbiddenError("You wrote this test case, so someone else has to approve it")

    version = _get_current_version(db, case)
    from datetime import UTC, datetime

    version.approved_by = actor_user_id
    version.approved_at = datetime.now(UTC)
    case.status = "approved"
    case.reviewer_id = None
    bump_row_version(case)

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.approved",
        entity_type="test_case",
        entity_id=case.id,
        metadata={"version_number": version.version_number},
    )
    _notify_author_of_decision(db, tenant_id, actor_user_id, case, "approved")
    db.commit()
    return case


def request_changes_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    comment_body: str,
    expected_version: int | None = None,
) -> TestCase:
    """Reviewer-only (or Admin). Reuses the Comment infrastructure (Phase 8)
    to carry the feedback, and sends the case back to 'draft' -- the same
    forward-only status machine submit_for_review/approve already use, not
    a new 'changes_requested' status."""
    from app.schemas.comment import CommentCreateRequest
    from app.services import comment_service

    case = _get_test_case_or_404(db, tenant_id, test_case_id, for_update=True)
    check_row_version(case, expected_version, "test case")

    if case.status != "ready_for_review":
        raise ConflictError(f"Cannot request changes from status '{case.status}'")
    _authorize_reviewer(case, role_code, actor_user_id)

    case.status = "draft"
    case.reviewer_id = None
    bump_row_version(case)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.changes_requested",
        entity_type="test_case",
        entity_id=case.id,
    )
    _notify_author_of_decision(
        db, tenant_id, actor_user_id, case, "sent back with requested changes"
    )
    # Last, because it commits: the lock is held until status and comment are saved.
    comment_service.create_comment(
        db,
        tenant_id,
        role_code,
        actor_user_id,
        "test_case",
        case.id,
        CommentCreateRequest(body=comment_body, mentioned_user_ids=[]),
    )
    # The tenant setting ends with the transaction (ADR-007); the caller still reads.
    set_tenant_context(db, str(tenant_id))
    return case


def deprecate_test_case(
    db: Session, tenant_id: UUID, actor_user_id: UUID, test_case_id: UUID
) -> TestCase:
    """Caller must already hold testcase.deprecate (manager/admin only)."""
    case = _get_test_case_or_404(db, tenant_id, test_case_id, for_update=True)

    if case.status == "deprecated":
        raise ConflictError("Test case is already deprecated")

    previous_status = case.status
    case.status = "deprecated"
    bump_row_version(case)

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.deprecated",
        entity_type="test_case",
        entity_id=case.id,
        metadata={"previous_status": previous_status},
    )
    db.commit()
    return case
