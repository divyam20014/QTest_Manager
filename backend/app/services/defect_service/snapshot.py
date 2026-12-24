"""The tracked-field snapshot and the verification / fix-build checks."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError
from app.models.audit import AuditLog
from app.models.defect import Defect
from app.models.tenant import Tenant
from app.models.test_asset import Build, Release

# --- snapshot ---------------------------------------------------------------------------

_TRACKED = (
    "title",
    "description",
    "preconditions",
    "repro_steps",
    "expected_result",
    "actual_result",
    "environment",
    "environment_id",
    "build_found",
    "found_in_build_id",
    "severity",
    "priority",
    "status",
    "resolution",
    "root_cause",
    "root_cause_notes",
    "assigned_to",
    "module_id",
    "task_id",
    "labels",
    "fix_version",
    "fixed_in_release_id",
    "target_release_id",
    "fixed_in_build_id",
)


def _release_named(db: Session, tenant_id: UUID, project_id: UUID, name: str | None) -> UUID | None:
    """The project's release that a typed or picked fix version names (same name, ignoring
    case and surrounding spaces), if any. The form offers the releases by name, and release
    readiness looks only at the structured target release."""
    if not name or not name.strip():
        return None
    return db.execute(
        select(Release.id)
        .where(
            Release.tenant_id == tenant_id,
            Release.project_id == project_id,
            func.lower(func.trim(Release.name)) == name.strip().lower(),
        )
        .limit(1)
    ).scalar_one_or_none()


def _check_fix_build_release(
    db: Session, build_id: UUID | None, release_id: UUID | None, errors: dict[str, str]
) -> None:
    """A build that belongs to a release cannot be the fix for a different one (ADR-156)."""
    if build_id is None or release_id is None or "fixed_in_build_id" in errors:
        return
    build_release = db.execute(
        select(Build.release_id).where(Build.id == build_id)
    ).scalar_one_or_none()
    if build_release is not None and build_release != release_id:
        errors["fixed_in_build_id"] = "That build belongs to a different release"


def requires_verify_before_close(db: Session, tenant_id: UUID) -> bool:
    return bool(
        db.execute(
            select(Tenant.require_verify_before_close).where(Tenant.id == tenant_id)
        ).scalar_one()
    )


def check_independent_verification(
    db: Session, defect: Defect, actor_user_id: UUID, role_code: str, target: str
) -> None:
    """ADR-156: whoever marked a defect Fixed does not verify or close their own fix, unless an
    Admin does. Applies from Fixed or Retest, where the fix is being checked."""
    if target not in ("Verified", "Closed") or defect.status not in ("Fixed", "Retest"):
        return
    if role_code == "admin":
        return
    fixer = db.execute(
        select(AuditLog.user_id)
        .where(
            AuditLog.tenant_id == defect.tenant_id,
            AuditLog.entity_type == "defect",
            AuditLog.entity_id == defect.id,
            AuditLog.action == "defect.status_changed",
            AuditLog.event_metadata["to"].as_string() == "Fixed",
        )
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if fixer is not None and fixer == actor_user_id:
        raise ForbiddenError("You marked this defect Fixed, so someone else has to verify the fix")


def _snapshot(defect: Defect) -> dict[str, Any]:
    snap = {name: getattr(defect, name) for name in _TRACKED}
    snap["labels"] = list(defect.labels or [])
    return snap
