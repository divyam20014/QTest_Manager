"""Updating and deleting a defect."""

from collections.abc import Collection
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_diff import audit_diff
from app.core.concurrency import bump_row_version, check_row_version
from app.core.errors import ForbiddenError
from app.core.field_standards import (
    resolution_error,
)
from app.models.defect import Defect
from app.models.test_asset import Build, Release
from app.schemas.defect import (
    DefectUpdateRequest,
)
from app.services import (
    task_service,
)
from app.services.defect_service.access import (
    _get_defect_or_404,
    _get_project_or_404,
    _require_project_access,
    can_assign,
)
from app.services.defect_service.snapshot import _check_fix_build_release, _release_named, _snapshot
from app.services.defect_service.steps import (
    _steps_from_request,
    effective_repro_steps,
    render_steps_text,
    steps_to_json,
)
from app.services.defect_service.validation import (
    _blank,
    _check_asset,
    _check_assignee,
    _check_environment_id,
    _check_module,
    _check_option,
    _enforce_environment_rules,
    _fields_error,
    _md,
    _plain,
)
from app.services.defect_service.workflow import _notify_user

# --- update -----------------------------------------------------------------------------


def update_defect(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    defect_id: UUID,
    req: DefectUpdateRequest,
    *,
    permissions: Collection[str] | None = None,
) -> Defect:
    defect = _get_defect_or_404(db, tenant_id, defect_id, for_update=True)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)

    changes = req.model_dump(exclude_unset=True)
    check_row_version(defect, changes.pop("expected_version", None), "defect")
    if (
        "assigned_to" in changes
        and changes["assigned_to"] != defect.assigned_to
        and not can_assign(role_code, permissions)
    ):
        raise ForbiddenError("Missing permission: defect.assign")
    before = _snapshot(defect)
    errors: dict[str, str] = {}

    if "title" in changes:
        if req.title is None:
            errors["title"] = "Title cannot be cleared"
        else:
            defect.title = req.title
    for name in ("description", "expected_result", "actual_result"):
        if name in changes:
            value = _md(changes[name])
            # A legacy row is never refused for a field it already had empty: only a
            # request that blanks a value the row currently has.
            if _blank(value) and not _blank(getattr(defect, name)):
                errors[name] = f"{name.replace('_', ' ').capitalize()} cannot be cleared"
            else:
                setattr(defect, name, value)
    if "preconditions" in changes:
        defect.preconditions = _md(req.preconditions)
    if "root_cause_notes" in changes:
        defect.root_cause_notes = _md(req.root_cause_notes)
    if "repro_steps" in changes or "steps_to_reproduce" in changes:
        steps = _steps_from_request(req.repro_steps, req.steps_to_reproduce) or []
        if not steps and effective_repro_steps(defect):
            errors["repro_steps"] = "At least one step to reproduce is required"
        else:
            rows = steps_to_json(steps) if steps else None
            defect.repro_steps = rows
            defect.steps_to_reproduce = render_steps_text(rows) if rows else None
    for name, key in (("severity", "defect_severity"), ("priority", "defect_priority")):
        if name in changes:
            value = changes[name]
            if value is None:
                errors[name] = f"{name.capitalize()} cannot be cleared"
            elif value != getattr(defect, name):
                _check_option(db, tenant_id, key, value, name, errors)
                if name not in errors:
                    setattr(defect, name, value)
    if "environment" in changes or "environment_id" in changes:
        env_text = (
            _plain(changes["environment"]) if "environment" in changes else defect.environment
        )
        env_id = changes["environment_id"] if "environment_id" in changes else defect.environment_id
        if "environment_id" in changes:
            _check_environment_id(db, tenant_id, env_id, errors)
        had_environment = not _blank(defect.environment) or defect.environment_id is not None
        if "environment_id" in errors:
            pass
        elif _blank(env_text) and env_id is None and had_environment:
            errors["environment"] = "Environment cannot be cleared"
        else:
            _enforce_environment_rules(
                db, tenant_id, role_code, project.id, "defect.edit", env_text, env_id
            )
            defect.environment = env_text
            defect.environment_id = env_id
    if "build_found" in changes:
        defect.build_found = _plain(req.build_found)
    if "found_in_build_id" in changes:
        _check_asset(
            db, tenant_id, Build, req.found_in_build_id, project.id, "found_in_build_id", errors
        )
        defect.found_in_build_id = req.found_in_build_id
    if "fix_version" in changes:
        defect.fix_version = _plain(req.fix_version)
        if "target_release_id" not in changes:
            named = _release_named(db, tenant_id, project.id, req.fix_version)
            if named is not None:
                defect.target_release_id = named
    if "fixed_in_release_id" in changes:
        _check_asset(
            db,
            tenant_id,
            Release,
            req.fixed_in_release_id,
            project.id,
            "fixed_in_release_id",
            errors,
        )
        defect.fixed_in_release_id = req.fixed_in_release_id
    if "target_release_id" in changes:
        _check_asset(
            db, tenant_id, Release, req.target_release_id, project.id, "target_release_id", errors
        )
        defect.target_release_id = req.target_release_id
    if "fixed_in_build_id" in changes:
        _check_asset(
            db, tenant_id, Build, req.fixed_in_build_id, project.id, "fixed_in_build_id", errors
        )
        defect.fixed_in_build_id = req.fixed_in_build_id
    if "fixed_in_build_id" in changes or "fixed_in_release_id" in changes:
        _check_fix_build_release(db, defect.fixed_in_build_id, defect.fixed_in_release_id, errors)
    if "labels" in changes:
        defect.labels = req.labels if req.labels is not None else []
    if "root_cause" in changes:
        defect.root_cause = req.root_cause
    if "assigned_to" in changes:
        _check_assignee(db, project, req.assigned_to, errors)
        if "assigned_to" not in errors:
            defect.assigned_to = req.assigned_to
    if "module_id" in changes:
        _check_module(db, tenant_id, project.id, req.module_id, errors)
        if "module_id" not in errors:
            defect.module_id = req.module_id
    if "task_id" in changes:
        task_service.check_task_for_project(db, tenant_id, project.id, req.task_id, errors)
        if "task_id" not in errors:
            defect.task_id = req.task_id
    if "resolution" in changes:
        message = resolution_error(defect.status, req.resolution)
        if message is not None:
            errors["resolution"] = message
        else:
            defect.resolution = req.resolution
    if errors:
        db.rollback()
        raise _fields_error(errors)

    diff = audit_diff(before, _snapshot(defect))
    if diff:
        bump_row_version(defect)
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=actor_user_id,
            action="defect.updated",
            entity_type="defect",
            entity_id=defect.id,
            metadata={"fields": sorted(diff), "changes": diff},
        )
        if "assigned_to" in diff:
            record_audit_event(
                db,
                tenant_id=tenant_id,
                user_id=actor_user_id,
                action="defect.assigned",
                entity_type="defect",
                entity_id=defect.id,
                metadata={"changes": {"assigned_to": diff["assigned_to"]}},
            )
            if defect.assigned_to is not None:
                _notify_user(
                    db,
                    tenant_id,
                    actor_user_id,
                    defect.assigned_to,
                    "defect_assigned",
                    "A defect was assigned to you",
                    f'"{defect.title}" was assigned to you.',
                    defect,
                )
    db.commit()
    return defect


def delete_defect(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, defect_id: UUID
) -> None:
    """ADR-070: soft delete. The row (with its links, history and comments)
    is retained and included in tenant exports, but disappears from every
    list, count and report. Caller must already hold defect.delete."""
    defect = _get_defect_or_404(db, tenant_id, defect_id)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    defect.deleted_at = datetime.now(UTC)
    defect.deleted_by = actor_user_id
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.deleted",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "title": defect.title,
            "status": defect.status,
            "severity": defect.severity,
            "display_id": defect.display_id,
        },
    )
    db.commit()
