"""The status workflow: transitions, reopen, environment, build / release and root cause."""

from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_diff import audit_diff
from app.core.concurrency import bump_row_version, check_row_version
from app.core.errors import ConflictError, ForbiddenError, ValidationAppError
from app.core.field_standards import (
    ALLOWED_TRANSITIONS,
    CLOSED_DEFECT_STATUSES,
    DEFECT_STATUSES,
    RESOLUTION_RULES,
    resolution_error,
    transition_error,
)
from app.models.defect import Defect
from app.models.identity import User
from app.services import (
    notification_service,
)
from app.services.defect_service.access import (
    _get_defect_or_404,
    _get_project_or_404,
    _require_project_access,
    can_close,
    can_verify,
)
from app.services.defect_service.snapshot import (
    check_independent_verification,
    requires_verify_before_close,
)
from app.services.defect_service.validation import _enforce_environment_rules

# --- status workflow --------------------------------------------------------------------


def next_statuses(current: str) -> list[str]:
    """The statuses a defect in `current` may move to, in workflow order."""
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    return [s for s in DEFECT_STATUSES if s in allowed]


def _resolve_resolution(
    current_status: str,
    current_resolution: str | None,
    new_status: str,
    supplied: str | None,
) -> str | None:
    """The resolution a defect carries after moving to `new_status` (ADR-118).

    * New / Open / Assigned / In Progress / Retest / Reopened must not carry one: a
      supplied value is a 422, an existing one is cleared (so Fixed -> Retest and any
      move into Reopened drop the old resolution).
    * Fixed defaults to 'Fixed'; Closed keeps a valid existing resolution, defaults to
      'Fixed' when it comes from Fixed / Retest / Verified, and otherwise needs one.
    * Rejected needs one of Duplicate / Won't Fix / Cannot Reproduce / By Design / Not
      Applicable; Deferred and Verified may carry one but do not need it.
    """
    rule = RESOLUTION_RULES[new_status]
    if not rule.allowed:
        if supplied:
            raise ValidationAppError(
                f"A defect in status '{new_status}' must not carry a resolution",
                fields={"resolution": f"Not allowed for status '{new_status}'"},
            )
        return None
    value = supplied
    if value is None and current_resolution in rule.allowed:
        value = current_resolution
    if value is None and (
        new_status == "Fixed"
        or (new_status == "Closed" and current_status in ("Fixed", "Retest", "Verified"))
    ):
        value = "Fixed"
    message = resolution_error(new_status, value)
    if message is not None:
        raise ValidationAppError(message, fields={"resolution": message})
    return value


def _notify_user(
    db: Session,
    tenant_id: UUID,
    actor_user_id: UUID,
    recipient_id: UUID,
    notif_type: str,
    title: str,
    body: str,
    defect: Defect,
) -> None:
    user = db.execute(select(User).where(User.id == recipient_id)).scalar_one_or_none()
    if user is None:
        return
    notification_service.notify(
        db,
        tenant_id,
        actor_user_id,
        recipient_id,
        user.email,
        notif_type,
        title,
        body,
        "defect",
        defect.id,
    )


def apply_transition(
    db: Session,
    defect: Defect,
    new_status: str,
    *,
    actor_user_id: UUID,
    resolution: str | None = None,
    comment: str | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> None:
    """Moves `defect` to `new_status` after checking the transition table and the
    resolution rules (the caller has already checked permissions and confirmations):
    stamps closed_at / reopen counters, notifies, and writes the audit event with from /
    to values. Does not commit."""
    problem = transition_error(defect.status, new_status)
    if problem is not None:
        raise ConflictError(problem)
    if (
        new_status == "Closed"
        and defect.status in ("Fixed", "Retest")
        and requires_verify_before_close(db, defect.tenant_id)
    ):
        raise ConflictError(
            "This organization requires a fix to be Verified before the defect is Closed"
        )
    tenant_id = defect.tenant_id
    previous_status, previous_resolution = defect.status, defect.resolution
    new_resolution = _resolve_resolution(
        previous_status, previous_resolution, new_status, resolution
    )

    defect.status = new_status
    defect.resolution = new_resolution
    bump_row_version(defect)
    now = datetime.now(UTC)
    if new_status in CLOSED_DEFECT_STATUSES:
        defect.closed_at = now
    elif new_status == "Reopened":
        defect.closed_at = None
        defect.reopened_count += 1
        defect.last_reopened_at = now

    metadata: dict[str, Any] = {
        "from": previous_status,
        "to": new_status,
        "resolution": new_resolution,
        "changes": audit_diff(
            {"status": previous_status, "resolution": previous_resolution},
            {"status": new_status, "resolution": new_resolution},
        ),
    }
    if comment:
        metadata["comment"] = comment[:300]
    if new_status == "Reopened":
        metadata["reopened_count"] = defect.reopened_count
    metadata.update(extra_metadata or {})
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.reopened" if new_status == "Reopened" else "defect.status_changed",
        entity_type="defect",
        entity_id=defect.id,
        metadata=metadata,
    )

    if new_status in CLOSED_DEFECT_STATUSES:
        _notify_user(
            db,
            tenant_id,
            actor_user_id,
            defect.reported_by,
            "defect_closed",
            "Your defect was closed" if new_status == "Closed" else "Your defect was rejected",
            f'"{defect.title}" was {new_status.lower()}.',
            defect,
        )
    elif new_status == "Fixed":
        # F15: the tester who found it hears about the fix now, not only at Retest.
        _notify_user(
            db,
            tenant_id,
            actor_user_id,
            defect.reported_by,
            "defect_fixed",
            "A defect you reported was fixed",
            f'"{defect.title}" was fixed and is waiting to be verified.',
            defect,
        )
    elif new_status in ("Reopened", "Retest"):
        notif_type = "defect_reopened" if new_status == "Reopened" else "defect_retest"
        title = (
            "A defect was reopened" if new_status == "Reopened" else "A defect is ready for retest"
        )
        body = (
            f'"{defect.title}" was reopened.'
            if new_status == "Reopened"
            else f'"{defect.title}" is ready to be retested.'
        )
        recipients = {defect.reported_by}
        if defect.assigned_to is not None:
            recipients.add(defect.assigned_to)
        for recipient in recipients:
            _notify_user(db, tenant_id, actor_user_id, recipient, notif_type, title, body, defect)


def update_status(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    new_status: str,
    verification_confirmed: bool = False,
    resolution: str | None = None,
    comment: str | None = None,
    *,
    permissions: Collection[str] | None = None,
    expected_version: int | None = None,
) -> Defect:
    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=True)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    check_row_version(defect, expected_version, "defect")

    if new_status not in DEFECT_STATUSES:
        raise ValidationAppError(
            f"Unknown status: {new_status}", fields={"status": f"Unknown status '{new_status}'"}
        )
    # Permission before transition (as before ADR-118): a caller who may not close or
    # reopen is told so whatever the current status is.
    if new_status == "Closed":
        # BRD §3.2: "Update Defect Status to 'Closed': Tester No." -- defect.close, with
        # the legacy Admin / Manager tier as a fallback (ADR-118).
        if not can_close(role_code, permissions):
            raise ForbiddenError("Only Admin/Manager can close a defect")
        # Spec: "Closing requires verification confirmation" -- a distinct
        # explicit gesture, not merely that Verified exists earlier in the
        # sequence.
        if not verification_confirmed:
            raise ValidationAppError("Closing a defect requires explicit verification confirmation")
    elif new_status == "Verified" and not can_verify(permissions):
        # ADR-143 (R-9): saying a fix works is a test result, so whoever cannot run tests
        # cannot verify, their own fix included.
        raise ForbiddenError("Missing permission: testcase.execute")
    elif new_status == "Reopened" and not can_close(role_code, permissions):
        raise ForbiddenError("Only Admin/Manager can reopen a defect")
    problem = transition_error(defect.status, new_status)
    if problem is not None:
        raise ConflictError(problem)
    check_independent_verification(db, defect, actor_user_id, role_code, new_status)

    apply_transition(
        db,
        defect,
        new_status,
        actor_user_id=actor_user_id,
        resolution=resolution,
        comment=comment,
    )
    db.commit()
    return defect


REOPENABLE_STATUSES = tuple(
    s for s in DEFECT_STATUSES if "Reopened" in ALLOWED_TRANSITIONS.get(s, frozenset())
)


def reopen_defect(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    *,
    permissions: Collection[str] | None = None,
) -> Defect:
    """Tier 2 (PV-6.3), now mapped to the 'Reopened' status (ADR-118): a defect that is
    Fixed, Retest, Verified, Rejected or Closed moves to Reopened, counted in
    reopened_count / last_reopened_at, with the resolution cleared. Same elevated bar as
    closing a defect (`defect.close`, legacy Admin / Manager fallback)."""
    if not can_close(role_code, permissions):
        raise ForbiddenError("Only Admin/Manager can reopen a defect")

    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=True)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)

    if defect.status not in REOPENABLE_STATUSES:
        raise ConflictError(
            f"Cannot reopen a defect from status '{defect.status}'; "
            f"only {', '.join(REOPENABLE_STATUSES)} can be reopened"
        )
    apply_transition(db, defect, "Reopened", actor_user_id=actor_user_id)
    db.commit()
    return defect


def set_defect_environment(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    environment_id: UUID | None,
) -> Defect:
    """Tier 2 (PV-8.1): points a defect at a real Environment entity,
    same project-access check as update_root_cause."""
    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=True)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    _enforce_environment_rules(
        db, tenant_id, role_code, defect.project_id, "defect.create", None, environment_id
    )

    previous = defect.environment_id
    if previous != environment_id:
        bump_row_version(defect)
    defect.environment_id = environment_id

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.environment_set",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "environment_id": str(environment_id) if environment_id else None,
            "changes": audit_diff({"environment_id": previous}, {"environment_id": environment_id}),
        },
    )
    db.commit()
    return defect


def update_build_release(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    found_in_build_id: UUID | None,
    fixed_in_release_id: UUID | None,
) -> Defect:
    """Tier 2 (PV-8.2): classification metadata, same project-access check
    as update_root_cause -- not a workflow transition."""
    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=True)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)

    before = {
        "found_in_build_id": defect.found_in_build_id,
        "fixed_in_release_id": defect.fixed_in_release_id,
    }
    if (defect.found_in_build_id, defect.fixed_in_release_id) != (
        found_in_build_id,
        fixed_in_release_id,
    ):
        bump_row_version(defect)
    defect.found_in_build_id = found_in_build_id
    defect.fixed_in_release_id = fixed_in_release_id

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.build_release_set",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "found_in_build_id": str(found_in_build_id) if found_in_build_id else None,
            "fixed_in_release_id": str(fixed_in_release_id) if fixed_in_release_id else None,
            "changes": audit_diff(
                before,
                {
                    "found_in_build_id": found_in_build_id,
                    "fixed_in_release_id": fixed_in_release_id,
                },
            ),
        },
    )
    db.commit()
    return defect


def update_root_cause(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    root_cause: str | None,
) -> Defect:
    """Classification metadata, not a workflow transition -- same
    project-access check as add_link/update_status, no extra role gate."""
    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=True)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)

    previous = defect.root_cause
    if previous != root_cause:
        bump_row_version(defect)
    defect.root_cause = root_cause

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.root_cause_set",
        entity_type="defect",
        entity_id=defect.id,
        metadata={"from": previous, "to": root_cause},
    )
    db.commit()
    return defect
