"""Agent catalogue and per-organization agent settings (ADR-229)."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import SessionContext
from app.core.db import set_tenant_context
from app.core.errors import ConflictError
from app.models.ai_platform import AITenantAgentSetting
from app.schemas.ai_platform import (
    AgentDetailOut,
    AgentOut,
    AgentSettingsUpdate,
    AgentVersionOut,
    CapabilityOut,
)
from app.services.ai import registry
from app.services.ai.registry import AgentDef


def _capabilities(definition: AgentDef, permissions: set[str]) -> list[CapabilityOut]:
    return [
        CapabilityOut(
            key=c.key,
            name=c.name,
            description=c.description,
            target=c.target,
            output=c.output,
            permissions=list(c.permissions),
            tools=list(c.tools),
            allowed=all(p in permissions for p in ("ai.agent.run", *c.permissions)),
        )
        for c in definition.capabilities
    ]


def _summary(db: Session, ctx: SessionContext, key: str) -> tuple[AgentOut, AgentDef]:
    version, definition, enabled = registry.resolve_version(db, ctx.tenant_id, key)
    setting = registry.tenant_setting(db, ctx.tenant_id, key)
    out = AgentOut(
        key=definition.key,
        name=definition.name,
        category=definition.category,
        description=definition.description,
        version=definition.version,
        version_label=version.label,
        enabled=enabled,
        pinned=setting is not None and setting.pinned_version_id is not None,
        capabilities=_capabilities(definition, ctx.org_permissions),
    )
    return out, definition


def list_agents(db: Session, ctx: SessionContext) -> list[AgentOut]:
    set_tenant_context(db, str(ctx.tenant_id))
    return [_summary(db, ctx, key)[0] for key in sorted(registry.load_definitions())]


def get_agent(db: Session, ctx: SessionContext, key: str) -> AgentDetailOut:
    set_tenant_context(db, str(ctx.tenant_id))
    registry.get_definition(key)  # 404 for an unknown key
    summary, definition = _summary(db, ctx, key)
    setting = registry.tenant_setting(db, ctx.tenant_id, key)
    versions = registry.list_versions(db, key)
    return AgentDetailOut(
        **summary.model_dump(),
        purpose=definition.purpose,
        limitations=list(definition.limitations),
        instructions=definition.instructions.strip(),
        shared_instructions=definition.shared_instructions.strip(),
        versions=[
            AgentVersionOut(
                id=v.id,
                version=v.version,
                label=v.label,
                content_hash=v.content_hash,
                created_at=v.created_at,
            )
            for v in versions
        ],
        pinned_version_id=setting.pinned_version_id if setting is not None else None,
    )


def update_agent_settings(
    db: Session, ctx: SessionContext, key: str, body: AgentSettingsUpdate
) -> AgentDetailOut:
    """Switch an agent on or off for the organization, or pin it to one of its own
    earlier versions (rollback). Audited."""
    set_tenant_context(db, str(ctx.tenant_id))
    registry.get_definition(key)
    registry.sync(db)
    agent_id: UUID = registry.agent_id_for(db, key)
    setting = registry.tenant_setting(db, ctx.tenant_id, key)
    if setting is None:
        setting = AITenantAgentSetting(
            tenant_id=ctx.tenant_id, agent_id=agent_id, enabled=True, updated_by=ctx.user_id
        )
        db.add(setting)
    before = {
        "enabled": setting.enabled,
        "pinned_version_id": str(setting.pinned_version_id) if setting.pinned_version_id else None,
    }
    if body.enabled is not None:
        setting.enabled = body.enabled
    if body.unpin:
        setting.pinned_version_id = None
    elif body.pinned_version_id is not None:
        own = {v.id for v in registry.list_versions(db, key)}
        if body.pinned_version_id not in own:
            raise ConflictError("That version does not belong to this agent")
        setting.pinned_version_id = body.pinned_version_id
    setting.updated_by = ctx.user_id
    db.flush()
    after = {
        "enabled": setting.enabled,
        "pinned_version_id": str(setting.pinned_version_id) if setting.pinned_version_id else None,
    }
    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action="ai.agent.settings_changed",
        entity_type="ai_agent",
        entity_id=agent_id,
        metadata={"agent": key, "before": before, "after": after},
    )
    db.commit()
    return get_agent(db, ctx, key)
