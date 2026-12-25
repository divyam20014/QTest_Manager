"""A defect's change history."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.pagination import DEFAULT_LIST_CAP
from app.models.audit import AuditLog
from app.models.identity import User
from app.schemas.defect import (
    DefectHistoryEntryOut,
)
from app.services.defect_service.access import (
    _get_defect_or_404,
    _get_project_or_404,
    _require_project_access,
)

# --- history ----------------------------------------------------------------------------


def _history_changes(action: str, metadata: dict[str, Any]) -> dict[str, Any]:
    """`{field: {from, to}}` of an audit event, whatever shape its metadata has."""
    changes = metadata.get("changes")
    if isinstance(changes, dict) and changes:
        return changes
    if action in ("defect.status_changed", "defect.reopened") and "from" in metadata:
        return {"status": {"from": metadata.get("from"), "to": metadata.get("to")}}
    if action == "defect.root_cause_set":
        return {"root_cause": {"from": metadata.get("from"), "to": metadata.get("to")}}
    return {}


def get_defect_history(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    defect_id: UUID,
    limit: int = DEFAULT_LIST_CAP,
) -> list[DefectHistoryEntryOut]:
    """Status changes and other important updates for this defect (spec H),
    reusing the existing hash-chained audit_logs table filtered by entity
    rather than a separate history table -- defects are never updated
    outside of record_audit_event-covered paths, so audit_logs is already
    complete for this purpose."""
    defect = _get_defect_or_404(db, tenant_id, defect_id)
    project = _get_project_or_404(db, tenant_id, defect.project_id)
    _require_project_access(db, project, role_code, user_id)
    set_tenant_context(db, str(tenant_id))

    rows = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(
            AuditLog.tenant_id == tenant_id,
            AuditLog.entity_type == "defect",
            AuditLog.entity_id == defect_id,
        )
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    ).all()
    rows = list(reversed(rows))  # newest `limit` events, shown oldest first as before
    return [
        DefectHistoryEntryOut(
            id=log.id,
            action=log.action,
            user_id=log.user_id,
            user_name=user_name,
            event_metadata=log.event_metadata or {},
            created_at=log.created_at,
            changes=_history_changes(log.action, log.event_metadata or {}),
        )
        for log, user_name in rows
    ]
