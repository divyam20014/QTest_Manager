from importlib import import_module
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import ValidationAppError

OWNER_TYPE_TEST_CASE = "test_case"
OWNER_TYPE_DEFECT = "defect"
OWNER_TYPE_EXECUTION_STEP = "execution_step"
OWNER_TYPE_REQUIREMENT = "requirement"
OWNER_TYPE_TASK = "task"

# Owner type -> the service function that loads one entity under the caller's own
# project-visibility check.  Held as names and resolved on use, so this module imports
# no service: the services (and custom_field_service) import *it*, and a static import
# here would close a cycle (Stage 2, 4.5; tests/test_import_cycles.py).
_OWNER_LOADERS: dict[str, tuple[str, str]] = {
    OWNER_TYPE_TEST_CASE: ("app.services.test_case_service", "get_test_case"),
    OWNER_TYPE_DEFECT: ("app.services.defect_service", "get_defect"),
    OWNER_TYPE_EXECUTION_STEP: ("app.services.execution_service", "get_execution_step"),
    OWNER_TYPE_REQUIREMENT: ("app.services.requirement_service", "get_requirement"),
    OWNER_TYPE_TASK: ("app.services.task_service", "get_task"),
}


def authorize_owner_access(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, owner_type: str, owner_id: UUID
) -> None:
    """Shared polymorphic-ownership access check (Phase 7/ADR-049, reused by
    Phase 8's comments per ADR-050): a thing attached to an entity (a file,
    a comment) is never more visible than the entity itself -- dispatches
    to each owner type's own existing project-visibility check rather than
    duplicating it per feature."""
    loader = _OWNER_LOADERS.get(owner_type)
    if loader is None:
        raise ValidationAppError(f"Unsupported owner type: {owner_type}")
    module_name, function_name = loader
    getattr(import_module(module_name), function_name)(db, tenant_id, role_code, user_id, owner_id)
