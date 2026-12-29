"""AI analytics and evaluation baselines (ADR-234)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AnalyticsBaseline(BaseModel):
    suite: str
    agent: str
    capability: str
    agent_version: str | None
    model: str
    cases: int
    metrics: list[dict[str, Any]]
    run_at: datetime
    note: str | None = None


class AnalyticsCapabilityRow(BaseModel):
    agent: str
    agent_name: str
    capability: str
    capability_name: str
    runs: int
    runs_by_status: dict[str, int]
    success_rate: float | None
    with_warnings: int
    median_seconds: float | None
    p90_seconds: float | None
    model_calls_per_run: float | None
    tokens_per_run: int | None
    helpful: int
    not_helpful: int
    helpful_rate: float | None
    top_reasons: list[str]
    drafts_kept: int
    drafts_discarded: int
    keep_rate: float | None
    approvals_applied: int
    approvals_rejected: int
    apply_rate: float | None
    baseline: AnalyticsBaseline | None = None


class AnalyticsVersionRow(BaseModel):
    agent: str
    agent_name: str
    version: str
    runs: int
    success_rate: float | None
    median_seconds: float | None
    helpful_rate: float | None
    ratings: int
    first_run_at: datetime
    last_run_at: datetime


class AnalyticsTotals(BaseModel):
    runs: int
    success_rate: float | None
    helpful: int
    not_helpful: int
    helpful_rate: float | None


class AIAnalyticsOut(BaseModel):
    days: int
    totals: AnalyticsTotals
    capabilities: list[AnalyticsCapabilityRow]
    versions: list[AnalyticsVersionRow]
    baselines_without_use: list[AnalyticsBaseline]
