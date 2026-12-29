"""Who is asking, for the knowledge base and rule engine (ADR-230).

Both are used from routes (a SessionContext) and from agent tools (the run's Actor), so they
take this small shape instead of either. `role_code` is the access tier (admin, manager,
tester): a tester sees only the projects they belong to, as everywhere else (FR-PROJ-002).
"""

from dataclasses import dataclass
from uuid import UUID

from app.core.auth import SessionContext


@dataclass(frozen=True)
class Caller:
    tenant_id: UUID
    user_id: UUID
    role_code: str
    permissions: frozenset[str]

    @property
    def is_admin(self) -> bool:
        return self.role_code == "admin"


def from_context(ctx: SessionContext) -> Caller:
    """Organization-level answer: knowledge and rules are organization records."""
    return Caller(ctx.tenant_id, ctx.user_id, ctx.org_role_code, frozenset(ctx.org_permissions))
