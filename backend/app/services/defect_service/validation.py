"""Per-field validation shared by create and update."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationAppError
from app.core.text_sanitize import clean_plain, sanitize_markdown
from app.models.identity import User
from app.models.project import Project
from app.models.test_asset import Environment
from app.models.test_module import TestModule
from app.services import (
    field_option_service,
)
from app.services.project_service import is_assigned

# --- field validation -------------------------------------------------------------------


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _md(value: str | None) -> str | None:
    return sanitize_markdown(value) if value is not None else None


def _plain(value: str | None) -> str | None:
    return clean_plain(value) if value is not None else None


def _fields_error(fields: dict[str, str]) -> ValidationAppError:
    return ValidationAppError("Invalid fields: " + ", ".join(fields), fields=fields)


def _check_option(
    db: Session, tenant_id: UUID, key: str, code: str, field_name: str, errors: dict[str, str]
) -> None:
    try:
        field_option_service.validate_code(db, tenant_id, key, code)
    except ValidationAppError as exc:
        errors[field_name] = exc.message


def _check_assignee(
    db: Session, project: Project, assignee_id: UUID | None, errors: dict[str, str]
) -> None:
    """Pass 2 / ADR-118: Defect.assigned_to must be an ACTIVE user of this tenant who is
    a member of the defect's project -- never any tenant user."""
    if assignee_id is None:
        return
    assignee = db.execute(select(User).where(User.id == assignee_id)).scalar_one_or_none()
    if assignee is None or assignee.tenant_id != project.tenant_id or not assignee.is_active:
        errors["assigned_to"] = "assigned_to must be an active user in this tenant"
    elif not is_assigned(db, project, assignee_id):
        errors["assigned_to"] = "assigned_to must be a member of this defect's project"


def _check_module(
    db: Session, tenant_id: UUID, project_id: UUID, module_id: UUID | None, errors: dict[str, str]
) -> None:
    if module_id is None:
        return
    module = db.execute(
        select(TestModule.id).where(
            TestModule.tenant_id == tenant_id,
            TestModule.id == module_id,
            TestModule.project_id == project_id,
        )
    ).scalar_one_or_none()
    if module is None:
        errors["module_id"] = "module_id must belong to this defect's project"


def _check_asset(
    db: Session,
    tenant_id: UUID,
    model: Any,
    asset_id: UUID | None,
    project_id: UUID | None,
    field_name: str,
    errors: dict[str, str],
) -> None:
    if asset_id is None:
        return
    stmt = select(model.id).where(model.tenant_id == tenant_id, model.id == asset_id)
    if project_id is not None and hasattr(model, "project_id"):
        stmt = stmt.where(model.project_id == project_id)
    if db.execute(stmt).scalar_one_or_none() is None:
        errors[field_name] = f"{field_name} was not found in this project"


def _check_environment_id(
    db: Session, tenant_id: UUID, environment_id: UUID | None, errors: dict[str, str]
) -> None:
    if environment_id is None:
        return
    found = db.execute(
        select(Environment.id).where(
            Environment.tenant_id == tenant_id, Environment.id == environment_id
        )
    ).scalar_one_or_none()
    if found is None:
        errors["environment_id"] = "environment_id was not found"


def _enforce_environment_rules(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    project_id: UUID,
    action_code: str,
    environment_name: str | None,
    environment_id: UUID | None,
) -> None:
    """RBAC Phase 4 (ADR-092): environment_restriction access rules. Resolves
    the environment's name (free text or Environment row) and lets the rule
    engine decide; a no-op when the tenant has no enabled rules."""
    from app.core import access_rules

    name = environment_name
    if environment_id is not None:
        name = (
            db.execute(
                select(Environment.name).where(
                    Environment.tenant_id == tenant_id, Environment.id == environment_id
                )
            ).scalar_one_or_none()
            or name
        )
    access_rules.enforce_environment(
        db,
        tenant_id=tenant_id,
        role_code=role_code,
        action_code=action_code,
        project_id=project_id,
        environment=name,
    )
