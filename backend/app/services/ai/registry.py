"""Agent registry (ADR-229).

Agent definitions are TOML files in ./agents, reviewed like code. `_shared.toml` is
the instruction layer every agent gets. A definition's content hash covers the agent
file and the shared layer, so changing either creates a new version.

Versions are stored in `ai_agents` / `ai_agent_versions` the first time they are seen
(`sync`), with INSERT ... ON CONFLICT DO NOTHING, so any number of API and worker
processes can sync at once. The application can only insert into those tables, never
change or remove a row: every run points at the exact definition it used, and an
organization can pin an agent to an earlier version.
"""

import hashlib
import json
import tomllib
from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.ai_platform import AIAgent, AIAgentVersion, AITenantAgentSetting

AGENTS_DIR = Path(__file__).parent / "agents"
SHARED_FILE = "_shared.toml"
MODEL_TIERS = ("standard", "fast")
TARGET_TYPES = ("requirement", "test_case", "defect", "project", "none")
CATEGORIES = ("test_design", "defects", "management", "insurance", "documents")


class AgentDefinitionError(ValueError):
    """An agent file is malformed. Raised at load time, so a bad file fails the tests
    and the app start instead of a run."""


@dataclass(frozen=True)
class CapabilityDef:
    key: str
    name: str
    description: str
    target: str
    permissions: tuple[str, ...]
    tools: tuple[str, ...]
    output: str
    # ADR-231: other agents this capability asks for part of its work (a workflow). Their
    # instructions are used for those model calls and their version is recorded per step.
    consults: tuple[str, ...] = ()
    # ADR-235: "fast" runs on local_ai_fast_model when one is configured.
    model_tier: str = "standard"


@dataclass(frozen=True)
class AgentDef:
    key: str
    version: str
    name: str
    category: str
    description: str
    purpose: str
    instructions: str
    limitations: tuple[str, ...]
    capabilities: tuple[CapabilityDef, ...]
    shared_version: str
    shared_instructions: str
    content_hash: str

    def capability(self, key: str) -> CapabilityDef:
        for cap in self.capabilities:
            if cap.key == key:
                return cap
        raise NotFoundError(f"Agent '{self.key}' has no capability '{key}'")

    def preamble(self) -> str:
        """Shared layer, then the agent's own instructions: what goes ahead of every
        task prompt this agent sends."""
        return f"{self.shared_instructions.strip()}\n\n{self.instructions.strip()}\n\n"

    def to_json(self) -> dict:
        return {
            "key": self.key,
            "version": self.version,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "purpose": self.purpose,
            "instructions": self.instructions,
            "limitations": list(self.limitations),
            "capabilities": [
                {
                    "key": c.key,
                    "name": c.name,
                    "description": c.description,
                    "target": c.target,
                    "permissions": list(c.permissions),
                    "tools": list(c.tools),
                    "output": c.output,
                    **({"consults": list(c.consults)} if c.consults else {}),
                    **({"model_tier": c.model_tier} if c.model_tier != "standard" else {}),
                }
                for c in self.capabilities
            ],
            "shared_version": self.shared_version,
            "shared_instructions": self.shared_instructions,
        }


def _require(data: dict, field: str, kind: type, source: str) -> object:
    value = data.get(field)
    if not isinstance(value, kind) or (isinstance(value, str) and not value.strip()):
        raise AgentDefinitionError(f"{source}: '{field}' is missing or not a {kind.__name__}")
    return value


def _hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_agent(raw: dict, shared: dict, source: str) -> AgentDef:
    """Builds an AgentDef from parsed TOML, checking every field. Tools and capability
    handlers are checked against the code by `validate_against_code`."""
    caps_raw = raw.get("capabilities")
    if not isinstance(caps_raw, list) or not caps_raw:
        raise AgentDefinitionError(f"{source}: an agent needs at least one [[capabilities]]")
    capabilities = []
    seen: set[str] = set()
    for i, cap in enumerate(caps_raw):
        where = f"{source} capability {i + 1}"
        key = str(_require(cap, "key", str, where))
        if key in seen:
            raise AgentDefinitionError(f"{where}: duplicate key '{key}'")
        seen.add(key)
        target = str(_require(cap, "target", str, where))
        if target not in TARGET_TYPES:
            raise AgentDefinitionError(f"{where}: target must be one of {TARGET_TYPES}")
        permissions = cap.get("permissions", [])
        tools = cap.get("tools", [])
        consults = cap.get("consults", [])
        if not all(isinstance(v, list) for v in (permissions, tools, consults)):
            raise AgentDefinitionError(f"{where}: permissions, tools and consults must be lists")
        model_tier = cap.get("model_tier", "standard")
        if model_tier not in MODEL_TIERS:
            raise AgentDefinitionError(f"{where}: model_tier must be one of {MODEL_TIERS}")
        capabilities.append(
            CapabilityDef(
                key=key,
                name=str(_require(cap, "name", str, where)),
                description=str(_require(cap, "description", str, where)),
                target=target,
                permissions=tuple(str(p) for p in permissions),
                tools=tuple(str(t) for t in tools),
                output=str(_require(cap, "output", str, where)),
                consults=tuple(str(c) for c in consults),
                model_tier=model_tier,
            )
        )
    category = str(_require(raw, "category", str, source))
    if category not in CATEGORIES:
        raise AgentDefinitionError(f"{source}: category must be one of {CATEGORIES}")
    limitations = raw.get("limitations", [])
    if not isinstance(limitations, list):
        raise AgentDefinitionError(f"{source}: limitations must be a list")

    shared_version = str(_require(shared, "version", str, SHARED_FILE))
    shared_instructions = str(_require(shared, "instructions", str, SHARED_FILE))
    hash_input = {"agent": raw, "shared": shared}
    return AgentDef(
        key=str(_require(raw, "key", str, source)),
        version=str(_require(raw, "version", str, source)),
        name=str(_require(raw, "name", str, source)),
        category=category,
        description=str(_require(raw, "description", str, source)),
        purpose=str(_require(raw, "purpose", str, source)).strip(),
        instructions=str(_require(raw, "instructions", str, source)),
        limitations=tuple(str(item) for item in limitations),
        capabilities=tuple(capabilities),
        shared_version=shared_version,
        shared_instructions=shared_instructions,
        content_hash=_hash(hash_input),
    )


@lru_cache(maxsize=1)
def load_definitions(directory: Path = AGENTS_DIR) -> dict[str, AgentDef]:
    """Every agent definition on disk, keyed by agent key. Cached: the files ship with
    the code and change only on deploy."""
    with (directory / SHARED_FILE).open("rb") as fh:
        shared = tomllib.load(fh)
    agents: dict[str, AgentDef] = {}
    for path in sorted(directory.glob("*.toml")):
        if path.name == SHARED_FILE:
            continue
        with path.open("rb") as fh:
            try:
                raw = tomllib.load(fh)
            except tomllib.TOMLDecodeError as exc:
                raise AgentDefinitionError(f"{path.name}: {exc}") from exc
        agent = parse_agent(raw, shared, path.name)
        if agent.key != path.stem:
            raise AgentDefinitionError(f"{path.name}: key must match the file name")
        agents[agent.key] = agent
    return agents


def validate_against_code(
    agents: dict[str, AgentDef], handlers: Collection[str], tool_names: Collection[str]
) -> None:
    """Every declared tool and capability must exist in code, and a capability key must
    belong to one agent only (routes look capabilities up by key). The handler and tool
    tables are passed in (`executions.validate_registry`) so this module imports neither."""
    owners: dict[str, str] = {}
    for agent in agents.values():
        for cap in agent.capabilities:
            if cap.key in owners:
                raise AgentDefinitionError(
                    f"capability '{cap.key}' is declared by both '{owners[cap.key]}' "
                    f"and '{agent.key}'"
                )
            owners[cap.key] = agent.key
            if cap.key not in handlers:
                raise AgentDefinitionError(f"{agent.key}: no handler for capability '{cap.key}'")
            for tool in cap.tools:
                if tool not in tool_names:
                    raise AgentDefinitionError(f"{agent.key}.{cap.key}: unknown tool '{tool}'")
            for consulted in cap.consults:
                if consulted not in agents or consulted == agent.key:
                    raise AgentDefinitionError(
                        f"{agent.key}.{cap.key}: cannot consult '{consulted}'"
                    )


def agent_for_capability(capability: str) -> AgentDef:
    for agent in load_definitions().values():
        for cap in agent.capabilities:
            if cap.key == capability:
                return agent
    raise NotFoundError(f"Unknown AI capability '{capability}'")


def get_definition(key: str) -> AgentDef:
    agent = load_definitions().get(key)
    if agent is None:
        raise NotFoundError("Agent not found")
    return agent


def _stored_current(db: Session, agents: dict[str, AgentDef]) -> dict[str, AIAgentVersion]:
    rows = db.execute(
        select(AIAgent.key, AIAgentVersion)
        .join(AIAgentVersion, AIAgentVersion.agent_id == AIAgent.id)
        .where(AIAgentVersion.content_hash.in_([a.content_hash for a in agents.values()]))
    ).all()
    return {
        key: version
        for key, version in rows
        if key in agents and agents[key].content_hash == version.content_hash
    }


def sync(db: Session) -> dict[str, AIAgentVersion]:
    """Makes sure the current definition of every agent is stored, and returns the
    stored current version per agent key. One read when everything is already stored;
    concurrent processes inserting the same version are harmless (ON CONFLICT)."""
    agents = load_definitions()
    current = _stored_current(db, agents)
    missing = [a for a in agents.values() if a.key not in current]
    if not missing:
        return current
    for agent in missing:
        db.execute(insert(AIAgent).values(key=agent.key).on_conflict_do_nothing())
        agent_id = db.execute(select(AIAgent.id).where(AIAgent.key == agent.key)).scalar_one()
        db.execute(
            insert(AIAgentVersion)
            .values(
                agent_id=agent_id,
                version=agent.version,
                content_hash=agent.content_hash,
                definition=agent.to_json(),
            )
            .on_conflict_do_nothing(constraint="uq_ai_agent_versions_hash")
        )
    db.flush()
    return _stored_current(db, agents)


def agent_id_for(db: Session, key: str) -> UUID:
    agent_id = db.execute(select(AIAgent.id).where(AIAgent.key == key)).scalar_one_or_none()
    if agent_id is None:
        raise NotFoundError("Agent not found")
    return agent_id


def list_versions(db: Session, key: str) -> list[AIAgentVersion]:
    return list(
        db.execute(
            select(AIAgentVersion)
            .join(AIAgent, AIAgent.id == AIAgentVersion.agent_id)
            .where(AIAgent.key == key)
            .order_by(AIAgentVersion.created_at.desc())
        )
        .scalars()
        .all()
    )


def tenant_setting(db: Session, tenant_id: UUID, key: str) -> AITenantAgentSetting | None:
    return db.execute(
        select(AITenantAgentSetting)
        .join(AIAgent, AIAgent.id == AITenantAgentSetting.agent_id)
        .where(AITenantAgentSetting.tenant_id == tenant_id, AIAgent.key == key)
    ).scalar_one_or_none()


def definition_from_version(version: AIAgentVersion) -> AgentDef:
    """Rebuilds the definition a stored (possibly older, pinned) version describes."""
    data = version.definition
    return AgentDef(
        key=data["key"],
        version=data["version"],
        name=data["name"],
        category=data["category"],
        description=data["description"],
        purpose=data["purpose"],
        instructions=data["instructions"],
        limitations=tuple(data.get("limitations", [])),
        capabilities=tuple(
            CapabilityDef(
                key=c["key"],
                name=c["name"],
                description=c["description"],
                target=c["target"],
                permissions=tuple(c["permissions"]),
                tools=tuple(c["tools"]),
                output=c["output"],
                consults=tuple(c.get("consults", [])),
                # Versions stored before ADR-235 have no tier: they ran on the standard model.
                model_tier=c.get("model_tier", "standard"),
            )
            for c in data["capabilities"]
        ),
        shared_version=data["shared_version"],
        shared_instructions=data["shared_instructions"],
        content_hash=version.content_hash,
    )


def resolve_version(
    db: Session, tenant_id: UUID, key: str
) -> tuple[AIAgentVersion, AgentDef, bool]:
    """The version a tenant runs for this agent (its pin, else the current one), the
    definition it describes, and whether the agent is enabled for the tenant."""
    current = sync(db)
    if key not in current:
        raise NotFoundError("Agent not found")
    setting = tenant_setting(db, tenant_id, key)
    enabled = setting.enabled if setting is not None else True
    if setting is not None and setting.pinned_version_id is not None:
        pinned = db.get(AIAgentVersion, setting.pinned_version_id)
        if pinned is not None:
            return pinned, definition_from_version(pinned), enabled
    version = current[key]
    return version, get_definition(key), enabled
