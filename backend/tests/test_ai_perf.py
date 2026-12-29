"""Phase 6 (ADR-234): timings of the non-model AI endpoints at a realistic volume.

Skipped unless AI_PERF=1. Run it on its own throwaway database, on a quiet machine:

    QTEST_TEST_DB=qtesthub_perf AI_PERF=1 .venv/Scripts/python -m pytest tests/test_ai_perf.py -s

It seeds one organization with 5,000 AI runs, 20,000 steps, 2,000 drafts and 1,000 ratings,
then times each endpoint (median of 7 calls after one warm-up). Results are printed and,
with AI_PERF_OUT=<file>, written as JSON. The assertions are loose ceilings that catch a
missing index, not targets.
"""

import json
import os
import statistics
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import SessionLocal, set_tenant_context
from app.services.ai import registry
from tests.ai_helpers import bootstrap_tenant, create_project, enable_ai, login_and_verify

pytestmark = pytest.mark.skipif(os.environ.get("AI_PERF") != "1", reason="set AI_PERF=1")

API = "/api/v1"
RUNS, STEPS_PER_RUN, DRAFTS, RATINGS = 5000, 4, 2000, 1000
CEILING_MS = 1500

SEED = """
WITH v AS (
    SELECT av.id FROM ai_agent_versions av JOIN ai_agents a ON a.id = av.agent_id
    WHERE a.key = 'qa_copilot' ORDER BY av.created_at DESC LIMIT 1
)
INSERT INTO ai_executions (
    id, tenant_id, agent_version_id, agent_key, capability, project_id, initiated_by, status,
    input, input_hash, result, model, created_at, started_at, finished_at
)
SELECT gen_random_uuid(), :tenant, (SELECT id FROM v),
       CASE WHEN g % 3 = 0 THEN 'qa_copilot' WHEN g % 3 = 1 THEN 'test_architect'
            ELSE 'defect_intelligence' END,
       CASE WHEN g % 3 = 0 THEN 'qa_status_report' WHEN g % 3 = 1 THEN 'brd_to_drafts'
            ELSE 'analyze_defect' END,
       :project, :user,
       CASE WHEN g % 20 = 0 THEN 'failed' WHEN g % 7 = 0 THEN 'completed_with_warnings'
            ELSE 'completed' END,
       '{}'::jsonb, md5(g::text),
       CASE WHEN g % 7 = 0 THEN '{"warnings": ["w"]}'::jsonb ELSE '{}'::jsonb END,
       'qwen3:4b',
       now() - (g % 85) * interval '1 day',
       now() - (g % 85) * interval '1 day',
       now() - (g % 85) * interval '1 day' + (30 + g % 90) * interval '1 second'
FROM generate_series(1, :runs) g
"""

SEED_STEPS = """
INSERT INTO ai_execution_steps (
    id, tenant_id, execution_id, seq, kind, name, status, model, prompt_tokens,
    completion_tokens, duration_ms, detail
)
SELECT gen_random_uuid(), e.tenant_id, e.id, s,
       CASE WHEN s = 1 THEN 'model_call' ELSE 'tool_call' END, 'step', 'succeeded', 'qwen3:4b',
       CASE WHEN s = 1 THEN 600 ELSE 0 END, CASE WHEN s = 1 THEN 300 ELSE 0 END, 1000, '{}'::jsonb
FROM ai_executions e CROSS JOIN generate_series(1, :steps) s
WHERE e.tenant_id = :tenant
"""

SEED_DRAFTS = """
INSERT INTO ai_draft_records (
    id, tenant_id, project_id, execution_id, entity_type, entity_id, status, title, findings,
    duplicates, meta
)
SELECT gen_random_uuid(), e.tenant_id, e.project_id, e.id, 'requirement', gen_random_uuid(),
       CASE WHEN n % 3 = 0 THEN 'pending' WHEN n % 3 = 1 THEN 'kept' ELSE 'discarded' END,
       'Draft requirement', '[]'::jsonb, '[]'::jsonb, '{}'::jsonb
FROM (
    SELECT id, tenant_id, project_id, row_number() OVER () AS n FROM ai_executions
    WHERE tenant_id = :tenant AND capability = 'brd_to_drafts' LIMIT :drafts
) e
"""

SEED_RATINGS = """
INSERT INTO ai_feedback (
    id, tenant_id, execution_id, agent_key, agent_version, capability, project_id, user_id, rating,
    reason, created_at, updated_at
)
SELECT gen_random_uuid(), e.tenant_id, e.id, e.agent_key, '1.1.0', e.capability, e.project_id,
       :user, CASE WHEN n % 4 = 0 THEN 'not_helpful' ELSE 'helpful' END,
       CASE WHEN n % 4 = 0 THEN 'incomplete' END, e.created_at, e.created_at
FROM (
    SELECT id, tenant_id, agent_key, capability, project_id, created_at,
           row_number() OVER () AS n
    FROM ai_executions WHERE tenant_id = :tenant LIMIT :ratings
) e
"""

ENDPOINTS = [
    ("task list, first page", "/ai/executions?page=1&page_size=25"),
    ("task list, filtered", "/ai/executions?page=1&page_size=25&status=failed"),
    ("dashboard", "/ai/dashboard"),
    ("analytics, 30 days", "/ai/analytics?days=30"),
    ("analytics, 90 days", "/ai/analytics?days=90"),
    ("reviews list", "/ai/reviews"),
    ("approvals, all", "/ai/approvals?status=all"),
]


def _time(client: TestClient, path: str) -> float:
    client.get(f"{API}{path}")
    samples = []
    for _ in range(7):
        started = time.perf_counter()
        response = client.get(f"{API}{path}")
        samples.append((time.perf_counter() - started) * 1000)
        assert response.status_code == 200, (path, response.text)
    return round(statistics.median(samples), 1)


def _profile(client: TestClient, path: str) -> None:
    """Prints the slowest SQL statements of one call (AI_PERF_PROFILE=<path>)."""
    from sqlalchemy import event

    from app.core.db import engine

    timings: list[tuple[float, str]] = []

    def before(conn, cursor, statement, parameters, context, executemany):
        conn.info["started"] = time.perf_counter()

    def after(conn, cursor, statement, parameters, context, executemany):
        timings.append(((time.perf_counter() - conn.info["started"]) * 1000, statement))

    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    try:
        client.get(f"{API}{path}")
    finally:
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)
    for ms, statement in sorted(timings, reverse=True)[:5]:
        print(f"{ms:8.1f} ms  {' '.join(statement.split())[:300]}")


def test_ai_endpoints_at_volume(client: TestClient, platform_admin: dict, owner_engine):
    tenant_id = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    enable_ai(client)
    project_id = create_project(client)["id"]
    user_id = client.get(f"{API}/auth/me").json()["data"]["user_id"]
    db = SessionLocal()
    try:
        registry.sync(db)  # the agent versions the seeded runs point at
        db.commit()
        set_tenant_context(db, tenant_id)
        params = {"tenant": tenant_id, "project": project_id, "user": user_id}
        db.execute(text(SEED), {**params, "runs": RUNS})
        db.execute(text(SEED_STEPS), {**params, "steps": STEPS_PER_RUN})
        db.execute(text(SEED_DRAFTS), {**params, "drafts": DRAFTS})
        db.execute(text(SEED_RATINGS), {**params, "ratings": RATINGS})
        db.commit()
    finally:
        db.close()
    # Statistics as autovacuum would keep them in production (the app role may not ANALYZE).
    if os.environ.get("AI_PERF_NO_ANALYZE") != "1":
        with owner_engine.begin() as conn:
            conn.execute(
                text("ANALYZE ai_executions, ai_execution_steps, ai_draft_records, ai_feedback")
            )

    if os.environ.get("AI_PERF_EXPLAIN"):
        db = SessionLocal()
        try:
            set_tenant_context(db, tenant_id)
            plan = (
                db.execute(
                    text("EXPLAIN (ANALYZE, BUFFERS) " + os.environ["AI_PERF_EXPLAIN"]),
                    {"tenant": tenant_id},
                )
                .scalars()
                .all()
            )
            print("\n".join(plan))
        finally:
            db.close()
    if os.environ.get("AI_PERF_PROFILE"):
        _profile(client, os.environ["AI_PERF_PROFILE"])
    results = {label: _time(client, path) for label, path in ENDPOINTS}
    report = {
        "volume": {
            "runs": RUNS,
            "steps": RUNS * STEPS_PER_RUN,
            "drafts": DRAFTS,
            "ratings": RATINGS,
        },
        "median_ms": results,
    }
    print(json.dumps(report, indent=2))
    if os.environ.get("AI_PERF_OUT"):
        with open(os.environ["AI_PERF_OUT"], "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    slow = {label: ms for label, ms in results.items() if ms > CEILING_MS}
    assert slow == {}
