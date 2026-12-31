"""The run context and model gateway (ADR-229).

A `RunContext` is what a capability handler works through while an execution runs in
the worker. It never gives a handler the provider or the database for writing directly:

- `call_model` is the only way to reach the model. It puts the shared and agent
  instructions ahead of the task prompt, asks for JSON constrained to the output
  contract, validates the answer against the same contract, retries once when the model
  times out, is unreachable or returns something malformed, records a step for every
  attempt, and meters the call in `ai_usage_logs`.
- `use_tool` is the only way to read or change records. A capability can use only the
  tools its agent file declares, with the initiating user's permissions on the run's
  project, and every use is recorded as a step.

ADR-236: for a few test case and defect tasks, and only when the organization allows it,
`call_model` first tries approved external models (external_routing.py decides). Whatever
happens there, the local model remains the fallback, so a call never depends on them.

Between steps the context checks whether the run was cancelled or ran out of time.

ADR-231: a long workflow runs in turns. `turn_over()` tells its handler that this turn has
used its time; the handler saves where it is and returns `CONTINUE`, and the run goes to
the back of the AI queue. A model call made for a consulted agent uses that agent's
instructions and records its version on the step.
"""

import time
from dataclasses import dataclass, field
from typing import Any, TypeVar
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai.base import (
    AIModelMissingError,
    AIProvider,
    AIProviderError,
    AITruncatedError,
    JSONResult,
)
from app.core.ai.external_provider import AIExternalError, units_for
from app.core.ai.prompts import PROMPT_VERSION, cap_lists
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import ForbiddenError
from app.core.logging import logger
from app.models.ai_platform import AIExecution, AIExecutionStep
from app.models.ai_usage import AIUsageLog
from app.services.ai import external_routing
from app.services.ai.model_choice import model_for
from app.services.ai.registry import AgentDef, CapabilityDef
from app.services.ai.tools import TOOLS

Contract = TypeVar("Contract", bound=BaseModel)

_MAX_DETAIL_CHARS = 2000

# A handler's status meaning "not finished: queue the next turn" (ADR-231).
CONTINUE = "continue"


@dataclass(frozen=True)
class Consulted:
    """Another agent a workflow asks for part of its work, as the tenant runs it."""

    agent: AgentDef
    version_label: str


class RunStopped(Exception):  # noqa: N818 -- control flow, not an error
    """Raised between steps when the run must stop: `status` is cancelled or timed_out."""

    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class ToolNotAllowedError(ForbiddenError):
    """A handler asked for a tool its capability does not declare."""


@dataclass
class Actor:
    """Who a run acts for, rebuilt from the database when the run starts, so a user who
    lost a permission or was deactivated after queueing it cannot run it."""

    tenant_id: UUID
    user_id: UUID
    role_code: str
    permissions: set[str]


@dataclass
class RunContext:
    db: Session
    execution: AIExecution
    agent: AgentDef
    capability: CapabilityDef
    actor: Actor
    provider: AIProvider
    deadline: float
    usage_action: str
    warnings: list[str] = field(default_factory=list)
    # What a handler has produced so far; kept as the result if a later step fails.
    partial: dict[str, Any] | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    turn_started: float = field(default_factory=time.monotonic)
    # ADR-236: the provider that gave the last answer ("local" or an external one).
    answered_by: str = "local"
    _seq: int = 0

    # --- bookkeeping ------------------------------------------------------------------

    def tenant_context(self) -> None:
        set_tenant_context(self.db, str(self.actor.tenant_id))

    def commit(self) -> None:
        self.db.commit()
        self.tenant_context()  # the RLS setting is transaction-local

    def progress(self, message: str) -> None:
        self.tenant_context()
        self.execution.progress = message[:200]
        self.commit()

    def turn_over(self) -> bool:
        """True once this turn has used its time (ADR-231): start no new model call."""
        return time.monotonic() - self.turn_started > get_settings().ai_workflow_turn_seconds

    def check_continue(self) -> None:
        """Between steps: stop if the user cancelled or the run is out of time."""
        self.tenant_context()
        cancelled = self.db.execute(
            select(AIExecution.cancel_requested).where(AIExecution.id == self.execution.id)
        ).scalar_one()
        if cancelled:
            raise RunStopped("cancelled", "Cancelled by the user")
        if time.monotonic() > self.deadline:
            limit = get_settings().ai_execution_timeout_seconds
            raise RunStopped("timed_out", f"The run passed its {limit:g}-second time limit")

    def record_step(
        self,
        *,
        kind: str,
        name: str,
        status: str,
        duration_ms: int = 0,
        model: str | None = None,
        prompt_version: str | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        detail: dict | None = None,
        error: str | None = None,
    ) -> None:
        self.tenant_context()
        if self._seq == 0:
            existing = self.db.execute(
                select(func.coalesce(func.max(AIExecutionStep.seq), 0)).where(
                    AIExecutionStep.execution_id == self.execution.id
                )
            ).scalar_one()
            self._seq = int(existing)
        self._seq += 1
        self.db.add(
            AIExecutionStep(
                tenant_id=self.actor.tenant_id,
                execution_id=self.execution.id,
                seq=self._seq,
                kind=kind,
                name=name,
                status=status,
                duration_ms=duration_ms,
                model=model,
                prompt_version=prompt_version,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                detail=_trim(detail),
                error=(error or None) and error[:1000],
            )
        )
        self.commit()

    # --- tools ----------------------------------------------------------------------------

    def permissions(self) -> set[str]:
        return self.actor.permissions

    def use_tool(self, name: str, **kwargs: Any) -> Any:
        self.check_continue()
        if name not in self.capability.tools:
            # Whatever a prompt or a record says, a capability cannot reach beyond its tools.
            self.record_step(
                kind="tool_call",
                name=name,
                status="skipped",
                error="Tool not declared for this capability",
            )
            raise ToolNotAllowedError(f"The '{self.capability.key}' capability cannot use '{name}'")
        tool = TOOLS[name]
        missing = [p for p in tool.permissions if p not in self.actor.permissions]
        if missing:
            self.record_step(
                kind="tool_call",
                name=name,
                status="failed",
                error=f"Missing permission: {missing[0]}",
            )
            raise ForbiddenError(f"Missing permission: {missing[0]}")
        started = time.monotonic()
        self.tenant_context()
        try:
            value, detail = tool.run(self, **kwargs)
        except Exception as exc:
            self.db.rollback()
            self.record_step(
                kind="tool_call",
                name=name,
                status="failed",
                duration_ms=_ms(started),
                error=getattr(exc, "message", None) or type(exc).__name__,
            )
            raise
        self.record_step(
            kind="tool_call",
            name=name,
            status="succeeded",
            duration_ms=_ms(started),
            detail=detail,
        )
        return value

    # --- model gateway --------------------------------------------------------------------

    def call_model(
        self,
        *,
        task: str,
        prompt: str,
        contract: type[Contract],
        schema: dict,
        max_tokens: int,
        consult: Consulted | None = None,
    ) -> Contract:
        """One validated model answer. Two attempts at most; each is a step. One usage row
        per call, whatever the number of attempts, so quotas count requests."""
        full_prompt = (consult.agent if consult else self.agent).preamble() + prompt
        on_behalf = (
            {"agent": consult.agent.key, "agent_version": consult.version_label} if consult else {}
        )
        external = self._try_external(
            task=task,
            prompt=full_prompt,
            contract=contract,
            schema=schema,
            max_tokens=max_tokens,
            consulted=consult is not None,
        )
        if external is not None:
            return external
        model = model_for(self.capability)
        standard = get_settings().local_ai_model
        attempts = 2
        tokens_in = tokens_out = 0
        last_error = ""
        attempt = 0
        while attempt < attempts:
            attempt += 1
            truncated = False
            self.check_continue()
            started = time.monotonic()
            answer: JSONResult | None = None
            try:
                answer = self.provider.complete_json(
                    task=task,
                    prompt=full_prompt,
                    schema=schema,
                    max_tokens=max_tokens,
                    model=model,
                )
                # ADR-235: lists beyond the schema's caps are trimmed, never rejected.
                parsed = cap_lists(contract.model_validate(answer.data))
            except AIModelMissingError as exc:
                if model == standard:
                    last_error = str(exc)
                    retry = False
                else:
                    # ADR-235: the fast model is configured but not installed. Record it and
                    # ask the standard model; this does not use up one of the two attempts.
                    self.record_step(
                        kind="model_call",
                        name=task,
                        status="failed",
                        duration_ms=_ms(started),
                        model=model,
                        prompt_version=PROMPT_VERSION,
                        detail={"attempt": attempt, "falling_back_to": standard, **on_behalf},
                        error=str(exc),
                    )
                    logger.warning(
                        "ai fast model missing, using the standard model execution_id=%s task=%s",
                        self.execution.id,
                        task,
                    )
                    model = standard
                    attempt -= 1
                    continue
            except AIProviderError as exc:
                last_error = str(exc)
                retry = exc.retryable and attempt < attempts
                truncated = isinstance(exc, AITruncatedError)
            except ValidationError as exc:
                last_error = f"The model's answer did not match the expected shape: {_first(exc)}"
                retry = attempt < attempts
            else:
                tokens_in += answer.prompt_tokens
                tokens_out += answer.completion_tokens
                self.record_step(
                    kind="model_call",
                    name=task,
                    status="succeeded",
                    duration_ms=_ms(started),
                    model=model,
                    prompt_version=PROMPT_VERSION,
                    prompt_tokens=answer.prompt_tokens,
                    completion_tokens=answer.completion_tokens,
                    detail={"attempt": attempt, "max_tokens": max_tokens, **on_behalf},
                )
                self._answered(self.provider.name, model)
                self._meter(tokens_in, tokens_out, success=True)
                return parsed
            if answer is not None:
                tokens_in += answer.prompt_tokens
                tokens_out += answer.completion_tokens
            self.record_step(
                kind="model_call",
                name=task,
                status="failed",
                duration_ms=_ms(started),
                model=model,
                prompt_version=PROMPT_VERSION,
                prompt_tokens=answer.prompt_tokens if answer else 0,
                completion_tokens=answer.completion_tokens if answer else 0,
                detail={
                    "attempt": attempt,
                    "retrying": retry,
                    "max_tokens": max_tokens,
                    **(
                        {"falling_back_to": standard}
                        if retry and not truncated and model != standard
                        else {}
                    ),
                    **on_behalf,
                },
                error=last_error,
            )
            if retry and not truncated:
                # ADR-236: a fast model that timed out or answered badly hands its second
                # attempt to the standard model.
                model = standard
            if truncated:
                # ADR-235: budgets sit close to the measured answer lengths; an answer cut
                # off by its budget gets one more try with twice the room.
                max_tokens *= 2
            logger.warning(
                "ai model call failed execution_id=%s task=%s attempt=%s retry=%s",
                self.execution.id,
                task,
                attempt,
                retry,
            )
            if not retry:
                break
        self._meter(tokens_in, tokens_out, success=False)
        raise AIProviderError(last_error)

    def _try_external(
        self,
        *,
        task: str,
        prompt: str,
        contract: type[Contract],
        schema: dict,
        max_tokens: int,
        consulted: bool,
    ) -> Contract | None:
        """ADR-236: an answer from the first external model that is allowed and gives a valid
        one, or None: the caller then asks the local model. Each provider gets one attempt,
        plus one with double the budget if its answer was cut off."""
        self.tenant_context()
        tenant_id = self.actor.tenant_id
        specs = external_routing.candidates(
            self.db, tenant_id, self.capability.key, task, consulted=consulted
        )
        for spec in specs:
            provider = external_routing.provider_for(spec)
            budget = max_tokens
            for attempt in (1, 2):
                self.check_continue()
                # Read again right before sending: an admin may just have switched it off.
                if not external_routing.tenant_allows_external(self.db, tenant_id):
                    return None
                reserved = external_routing.reserve(spec, prompt, budget)
                if reserved is None:
                    self.record_step(
                        kind="model_call",
                        name=task,
                        status="skipped",
                        model=spec.display_model,
                        error=f"{spec.label} is paused or has no allowance left today",
                    )
                    break
                started = time.monotonic()
                answer: JSONResult | None = None
                truncated = False
                pause = 0.0
                try:
                    answer = provider.complete_json(
                        task=task, prompt=prompt, schema=schema, max_tokens=budget, model=spec.model
                    )
                    parsed = cap_lists(contract.model_validate(answer.data))
                except AIProviderError as exc:
                    error = str(exc)
                    truncated = isinstance(exc, AITruncatedError)
                    pause = exc.pause_seconds if isinstance(exc, AIExternalError) else 0.0
                except ValidationError as exc:
                    # The field only: the message may quote the answer, and the shared
                    # provider state must hold no organization's text.
                    error = (
                        f"{spec.label}'s answer did not match the expected shape ({_where(exc)})"
                    )
                else:
                    tokens = (answer.prompt_tokens, answer.completion_tokens)
                    used = units_for(spec, *tokens) or reserved
                    external_routing.record_success(spec, reserved, used)
                    self.record_step(
                        kind="model_call",
                        name=task,
                        status="succeeded",
                        duration_ms=_ms(started),
                        model=spec.display_model,
                        prompt_version=PROMPT_VERSION,
                        prompt_tokens=tokens[0],
                        completion_tokens=tokens[1],
                        detail={"attempt": attempt, "max_tokens": budget, "external": True},
                    )
                    self._answered(spec.key, spec.display_model)
                    self._meter(*tokens, success=True)
                    return parsed
                retry = truncated and attempt == 1
                external_routing.record_failure(spec, error, pause)
                self.record_step(
                    kind="model_call",
                    name=task,
                    status="failed",
                    duration_ms=_ms(started),
                    model=spec.display_model,
                    prompt_version=PROMPT_VERSION,
                    prompt_tokens=answer.prompt_tokens if answer else 0,
                    completion_tokens=answer.completion_tokens if answer else 0,
                    detail={
                        "attempt": attempt,
                        "retrying": retry,
                        "max_tokens": budget,
                        "external": True,
                    },
                    error=error,
                )
                logger.warning(
                    "ai external model failed execution_id=%s task=%s provider=%s retry=%s",
                    self.execution.id,
                    task,
                    spec.key,
                    retry,
                )
                if not retry:
                    break
                budget *= 2
        return None

    def _answered(self, provider: str, model: str) -> None:
        """The run shows the model that actually answered (ADR-236)."""
        self.answered_by = provider
        self.tenant_context()
        self.execution.model = model

    def _meter(self, tokens_in: int, tokens_out: int, *, success: bool) -> None:
        self.prompt_tokens += tokens_in
        self.completion_tokens += tokens_out
        self.tenant_context()
        self.db.add(
            AIUsageLog(
                tenant_id=self.actor.tenant_id,
                user_id=self.actor.user_id,
                provider=self.answered_by if success else self.provider.name,
                action=self.usage_action,
                requirement_id=(
                    self.execution.target_id
                    if self.execution.target_type == "requirement"
                    else None
                ),
                execution_id=self.execution.id,
                prompt_tokens=tokens_in,
                completion_tokens=tokens_out,
                total_tokens=tokens_in + tokens_out,
                success=success,
            )
        )
        self.commit()

    def token_fields(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
        }


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _first(exc: ValidationError) -> str:
    return f"{_where(exc)}: {exc.errors()[0].get('msg', 'invalid')}"


def _where(exc: ValidationError) -> str:
    """The path of the first field that did not validate."""
    return ".".join(str(p) for p in exc.errors()[0].get("loc", ())) or "answer"


def _trim(detail: dict | None) -> dict | None:
    if detail is None:
        return None
    out: dict[str, Any] = {}
    for key, value in detail.items():
        if isinstance(value, str) and len(value) > _MAX_DETAIL_CHARS:
            value = value[:_MAX_DETAIL_CHARS] + "..."
        out[key] = value
    return out
