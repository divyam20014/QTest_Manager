"""A tester sees only the repository cases allocated to them (their My Repository list). The
suites, analytics, approvals, global library and settings pages are for the people who manage
the repository, so they are closed to a tester here as well as hidden in the menu."""

from fastapi import Depends

from app.core.auth import SessionContext, require_permission
from app.core.errors import ForbiddenError
from app.services.repository_service import is_assignee_scoped


def require_full_repository(code: str):
    """`require_permission(code)`, and not for a user who is limited to their own allocations."""
    inner = require_permission(code)

    def _checker(ctx: SessionContext = Depends(inner)) -> SessionContext:
        if is_assignee_scoped(ctx.org_role_code, ctx.org_permissions):
            raise ForbiddenError("This part of the repository is not available to your role")
        return ctx

    return _checker
