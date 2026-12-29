"""Saves an evaluation run's scores as baselines for AI analytics (ADR-234).

Used by the `--record` option of `ai_eval_brd.py`, `ai_eval_insurance.py` and
`ai_eval_copilot.py`. Each call writes one `ai_eval_runs` row per capability, in the
database named by DATABASE_URL. The rows are global (fixture data, no tenant) and can only
be added, never changed.
"""

from statistics import median
from typing import Any

from sqlalchemy import select

from app.core.ai import prompts
from app.core.db import SessionLocal
from app.models.ai_platform import AIAgent, AIAgentVersion, AIEvalRun
from app.services.ai import registry


def metric(
    key: str, label: str, value: float | int | None, unit: str = "", target: float | None = None
) -> dict[str, Any]:
    return {"key": key, "label": label, "value": value, "unit": unit, "target": target}


def ratio(key: str, label: str, part: int, whole: int, target: float | None = None) -> dict:
    """A share as a fraction (0-1) with its counts in the label."""
    value = round(part / whole, 3) if whole else None
    return metric(key, f"{label} ({part}/{whole})", value, "ratio", target)


def median_seconds(results: list[dict], key: str = "seconds") -> dict:
    values = [r[key] for r in results if isinstance(r.get(key), int | float)]
    return metric(
        "median_seconds", "Median model time", round(median(values), 1) if values else None, "s"
    )


def _agent_of(capability: str) -> tuple[str, str]:
    for agent in registry.load_definitions().values():
        if any(c.key == capability for c in agent.capabilities):
            return agent.key, agent.version
    raise ValueError(f"No agent declares the capability '{capability}'")


def record(
    suite: str,
    capability: str,
    model: str,
    cases: int,
    metrics: list[dict],
    note: str | None = None,
) -> None:
    agent_key, declared = _agent_of(capability)
    db = SessionLocal()
    try:
        version = db.execute(
            select(AIAgentVersion)
            .join(AIAgent, AIAgent.id == AIAgentVersion.agent_id)
            .where(AIAgent.key == agent_key, AIAgentVersion.version == declared)
            .order_by(AIAgentVersion.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        db.add(
            AIEvalRun(
                suite=suite,
                agent_key=agent_key,
                agent_version=version.label if version is not None else declared,
                capability=capability,
                model=model,
                prompt_version=prompts.PROMPT_VERSION,
                cases=cases,
                metrics=metrics,
                note=note,
            )
        )
        db.commit()
        print(f"recorded baseline: {capability} ({cases} cases)")
    finally:
        db.close()
