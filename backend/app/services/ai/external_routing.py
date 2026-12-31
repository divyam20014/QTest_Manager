"""Which external models a call may use, and their shared daily allowance (ADR-236).

A prompt leaves the server only when every one of these holds:

1. the capability is in `EXTERNAL_CAPABILITIES` (a constant: no setting can widen it);
2. the model task is the capability's own, not made on behalf of another agent;
3. the organization has switched on "Allow external AI" (read again before each call);
4. the provider has a key, and `AI_EXTERNAL_APPROVED` lists this provider for this task,
   which an operator does after its quality check (scripts/ai_eval_external.py) passed;
5. the provider is not paused and has allowance left today.

Otherwise the call runs on the local model, which always ends the list.

The allowance belongs to the server's API key, so it is one row per provider and model shared
by every organization (`ai_provider_state`). It holds counts and a fixed error text, never
prompts or organization names. Each update is its own short transaction, like the rate limit
counters: it must survive a rollback of the run.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.ai.external_provider import (
    ExternalProvider,
    ExternalSpec,
    estimate_units,
    external_specs,
)
from app.core.config import get_settings
from app.core.db import engine
from app.models.tenant import Tenant

# Capability -> the one model task it may send out. BRDs, policy documents, premiums, quotes,
# insurance rules, Copilot questions and reports are not here, so they always stay local. The
# BRD workflow also writes test cases, but as `brd_to_drafts`, so it stays local too.
EXTERNAL_CAPABILITIES: dict[str, str] = {
    "generate_test_cases": "generate_test_cases",
    "review_test_case": "review_test_case",
    "analyze_defect": "analyze_defect",
}


def approved_pairs() -> set[tuple[str, str]]:
    """(provider, task) pairs from AI_EXTERNAL_APPROVED, e.g. "groq:review_test_case"."""
    pairs = set()
    for item in get_settings().ai_external_approved.split(","):
        provider, _, task = item.strip().partition(":")
        if provider and task in EXTERNAL_CAPABILITIES.values():
            pairs.add((provider, task))
    return pairs


def tenant_allows_external(db: Session, tenant_id: UUID) -> bool:
    """Read from the database each time, so switching it off stops a run already under way."""
    return bool(
        db.execute(select(Tenant.ai_external_allowed).where(Tenant.id == tenant_id)).scalar()
    )


def candidates(
    db: Session, tenant_id: UUID, capability: str, task: str, *, consulted: bool
) -> list[ExternalSpec]:
    """The external models to try before the local one, in order; empty when not allowed."""
    if consulted or EXTERNAL_CAPABILITIES.get(capability) != task:
        return []
    approved = approved_pairs()
    specs = [s for s in external_specs() if s.configured and (s.key, task) in approved]
    if not specs or not tenant_allows_external(db, tenant_id):
        return []
    return specs


def provider_for(spec: ExternalSpec) -> ExternalProvider:
    return ExternalProvider(spec)


# --- shared allowance --------------------------------------------------------------------------

_ENSURE = text(
    "INSERT INTO ai_provider_state (provider, model) VALUES (:p, :m) ON CONFLICT DO NOTHING"
)
# One statement, so two workers cannot both take the last request. A new UTC day starts at 0.
_RESERVE = text(
    """
    UPDATE ai_provider_state SET
        requests = CASE WHEN day = :today THEN requests ELSE 0 END + 1,
        units = CASE WHEN day = :today THEN units ELSE 0 END + :units,
        day = :today
    WHERE provider = :p AND model = :m
      AND (paused_until IS NULL OR paused_until <= now())
      AND (:max_requests = 0
           OR CASE WHEN day = :today THEN requests ELSE 0 END < :max_requests)
      AND (:max_units = 0
           OR CASE WHEN day = :today THEN units ELSE 0 END + :units <= :max_units)
    RETURNING requests
    """
)
_TODAY = text("SELECT (now() AT TIME ZONE 'utc')::date")


def reserve(spec: ExternalSpec, prompt: str, max_tokens: int) -> int | None:
    """Takes one request and its likely usage from today's allowance. Returns the units
    reserved, or None when the provider is paused or has nothing left."""
    units = estimate_units(spec, prompt, max_tokens)
    key = {"p": spec.key, "m": spec.model}
    with engine.begin() as conn:
        conn.execute(_ENSURE, key)
        row = conn.execute(
            _RESERVE,
            {
                **key,
                "today": conn.execute(_TODAY).scalar_one(),
                "units": units,
                "max_requests": spec.daily_requests,
                "max_units": spec.daily_units,
            },
        ).first()
    return units if row is not None else None


def record_success(spec: ExternalSpec, reserved: int, used: int) -> None:
    """Replaces the reservation with what the call really used and clears the last error."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE ai_provider_state SET units = greatest(units + :delta, 0), "
                "last_success_at = now(), last_error = NULL, last_error_at = NULL, "
                "paused_until = NULL WHERE provider = :p AND model = :m"
            ),
            {"p": spec.key, "m": spec.model, "delta": used - reserved},
        )


def record_failure(spec: ExternalSpec, message: str, pause_seconds: float = 0.0) -> None:
    """Keeps the reservation (the provider may have counted the call) and pauses it."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE ai_provider_state SET last_error = :e, last_error_at = now(), "
                "paused_until = CASE WHEN :s > 0 THEN now() + make_interval(secs => :s) "
                "ELSE paused_until END WHERE provider = :p AND model = :m"
            ),
            {"p": spec.key, "m": spec.model, "e": message[:300], "s": float(pause_seconds)},
        )


# --- admin status ------------------------------------------------------------------------------


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def external_status() -> list[dict[str, Any]]:
    """Each provider's state for the admin AI settings screen. Never includes a key."""
    with engine.connect() as conn:
        rows = {
            (r.provider, r.model): r
            for r in conn.execute(
                text(
                    "SELECT provider, model, last_error, last_error_at, last_success_at, "
                    "day = (now() AT TIME ZONE 'utc')::date AS is_today, requests, units, "
                    "CASE WHEN paused_until > now() THEN paused_until END AS paused_until "
                    "FROM ai_provider_state"
                )
            )
        }
    approved = approved_pairs()
    out = []
    for spec in external_specs():
        row = rows.get((spec.key, spec.model))
        requests = row.requests if row is not None and row.is_today else 0
        units = row.units if row is not None and row.is_today else 0
        paused = row.paused_until if row is not None else None
        tasks = sorted(task for provider, task in approved if provider == spec.key)
        used_up = (spec.daily_requests and requests >= spec.daily_requests) or (
            spec.daily_units and units >= spec.daily_units
        )
        if not spec.configured:
            state = "not_configured"
        elif not tasks:
            state = "not_approved"
        elif paused is not None:
            state = "paused"
        elif used_up:
            state = "limit_reached"
        else:
            state = "ready"
        out.append(
            {
                "provider": spec.key,
                "label": spec.label,
                "model": spec.model or None,
                "state": state,
                "approved_tasks": tasks,
                "requests_left": (
                    max(spec.daily_requests - requests, 0) if spec.daily_requests else None
                ),
                "requests_limit": spec.daily_requests or None,
                "units_left": max(spec.daily_units - units, 0) if spec.daily_units else None,
                "units_limit": spec.daily_units or None,
                "unit": spec.unit,
                "paused_until": _iso(paused),
                "last_error": row.last_error if row is not None else None,
                "last_error_at": _iso(row.last_error_at) if row is not None else None,
                "last_success_at": _iso(row.last_success_at) if row is not None else None,
            }
        )
    return out
