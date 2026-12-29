"""API shapes for the AI platform (ADR-229): agents, agent settings, executions."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

ExecutionStatus = Literal[
    "created",
    "queued",
    "running",
    "waiting_for_input",
    "waiting_for_approval",
    "completed",
    "completed_with_warnings",
    "partially_completed",
    "failed",
    "cancelled",
    "expired",
]


class CapabilityOut(BaseModel):
    key: str
    name: str
    description: str
    target: str
    output: str
    permissions: list[str]
    tools: list[str]
    # Whether the current user holds every permission this capability needs (org level;
    # project roles can still narrow it on a given record).
    allowed: bool


class AgentVersionOut(BaseModel):
    id: UUID
    version: str
    label: str
    content_hash: str
    created_at: datetime


class AgentOut(BaseModel):
    key: str
    name: str
    category: str
    description: str
    version: str
    version_label: str
    enabled: bool
    pinned: bool
    capabilities: list[CapabilityOut]


class AgentDetailOut(AgentOut):
    purpose: str
    limitations: list[str]
    instructions: str
    shared_instructions: str
    versions: list[AgentVersionOut]
    pinned_version_id: UUID | None


class AgentSettingsUpdate(BaseModel):
    enabled: bool | None = None
    # A version id from the agent's own history, or null to follow the current version.
    pinned_version_id: UUID | None = None
    unpin: bool = False


class RunAgentRequest(BaseModel):
    capability: str = Field(min_length=1, max_length=100)
    target_id: UUID | None = None
    input: dict[str, Any] = Field(default_factory=dict)


class ExecutionStepOut(BaseModel):
    seq: int
    kind: str
    name: str
    status: str
    model: str | None
    prompt_version: str | None
    prompt_tokens: int
    completion_tokens: int
    duration_ms: int
    detail: dict | None
    error: str | None
    created_at: datetime


class ExecutionOut(BaseModel):
    id: UUID
    agent_key: str
    agent_name: str
    agent_version: str
    capability: str
    capability_name: str
    status: ExecutionStatus
    progress: str | None
    project_id: UUID | None
    target_type: str | None
    target_id: UUID | None
    initiated_by: UUID
    initiated_by_name: str | None
    model: str | None
    error: str | None
    result: dict | None
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    # True when this response returned an execution that was already running for the
    # same request, instead of starting a second one.
    reused: bool = False


class FeedbackIn(BaseModel):
    """ADR-234: the caller's rating of a finished AI run."""

    rating: Literal["helpful", "not_helpful"]
    reason: Literal["wrong", "incomplete", "made_up", "too_slow", "other"] | None = None
    comment: str | None = Field(default=None, max_length=1000)


class FeedbackOut(BaseModel):
    rating: Literal["helpful", "not_helpful"]
    reason: Literal["wrong", "incomplete", "made_up", "too_slow", "other"] | None = None
    comment: str | None = None
    updated_at: datetime


class ExecutionDetailOut(ExecutionOut):
    input: dict
    steps: list[ExecutionStepOut]
    my_feedback: FeedbackOut | None = None
