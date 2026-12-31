"""Phase 6 (ADR-234): security and permission sweep across the whole AI platform.

- Every AI table forces row-level security, except the product-level global tables.
- Every AI route carries a permission.
- An organization never reaches another organization's AI records by id.
- No free text a person typed, and no record text, reaches the metadata of an `ai.*` audit
  event.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import SessionLocal, set_tenant_context
from app.services import job_service
from tests.ai_helpers import (
    FakeProvider,
    add_user,
    bootstrap_tenant,
    client_for,
    create_project,
    drain_ai_jobs,
    enable_ai,
    login_and_verify,
    patch_provider,
)

API = "/api/v1"
# ai_provider_state: the server's shared external-AI allowance; no tenant data (ADR-236).
GLOBAL_AI_TABLES = {"ai_agents", "ai_agent_versions", "ai_eval_runs", "ai_provider_state"}
AI_PREFIXES = ("ai_", "insurance_", "premium_")
# Routes that only need a login, each for a stated reason. Anything new must carry a permission.
LOGIN_ONLY = {
    # Your own run (or any, with ai.agent.manage): readable and cancellable after losing
    # ai.agent.run, so nobody loses sight of work they started (ADR-229).
    "GET /api/v1/ai/executions/{execution_id}",
    "POST /api/v1/ai/executions/{execution_id}/cancel",
    # Checks ai.agent.run when the run starts (start_execution), like every agent action.
    "POST /api/v1/ai/assistant/query",
}
PLANTED = ("Jane Doe", "Ask Jane first", "Jane's renewal", "MH-01-AB-1234")


def _drain_jobs() -> None:
    db = SessionLocal()
    try:
        while job_service.run_once(db, exclude_types=job_service.AI_JOB_TYPES):
            pass
    finally:
        db.close()


@pytest.fixture
def two_orgs(client: TestClient, platform_admin: dict, monkeypatch) -> dict:
    tenant_a = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_a, "admin@horizon.com", "AdminPassw0rd!")
    enable_ai(client)
    project = create_project(client)
    add_user(client, "manager@horizon.com", role="manager", name="Mia Manager")

    other = TestClient(client.app)
    tenant_b = bootstrap_tenant(other, platform_admin, name="Northwind Assurance")["tenant"]["id"]
    login_and_verify(other, tenant_b, "admin@horizon.com", "AdminPassw0rd!")
    enable_ai(other)
    patch_provider(monkeypatch, FakeProvider())
    return {
        "tenant_id": tenant_a,
        "project_id": project["id"],
        "admin": client,
        "manager": client_for(client, tenant_a, "manager@horizon.com"),
        "other": other,
    }


def _run(client: TestClient, response) -> dict:
    assert response.status_code in (200, 202), response.text
    drain_ai_jobs()
    detail = client.get(f"{API}/ai/executions/{response.json()['data']['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()["data"]


def test_every_ai_table_forces_row_level_security_except_the_global_ones():
    db = SessionLocal()
    try:
        rows = db.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind = 'r'"
            )
        ).all()
    finally:
        db.close()
    ai_tables = {name: (rls, force) for name, rls, force in rows if name.startswith(AI_PREFIXES)}
    assert GLOBAL_AI_TABLES <= set(ai_tables)
    assert {"ai_feedback", "ai_approvals", "ai_executions", "premium_plan_versions"} <= set(
        ai_tables
    )
    unprotected = sorted(
        name
        for name, (rls, force) in ai_tables.items()
        if name not in GLOBAL_AI_TABLES and not (rls and force)
    )
    assert unprotected == []


def test_every_ai_route_carries_a_permission(client: TestClient):
    routes = [
        (sorted(route.methods or ()), route.path)
        for route in client.app.routes
        if getattr(route, "path", "").startswith(f"{API}/ai")
    ]
    assert len(routes) > 60
    recorded = {
        line.split("  ->  ")[0]: line.split("  ->  ")[1]
        for line in open("tests/route_permissions.txt", encoding="utf-8").read().splitlines()
        if "  ->  " in line
    }
    missing = []
    for methods, path in routes:
        for method in methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            guard = recorded.get(f"{method} {path}", "")
            if f"{method} {path}" in LOGIN_ONLY:
                assert guard == "signed-in", (method, path, guard)
                continue
            if "require_permission(" not in guard:
                missing.append(f"{method} {path}: {guard or 'not recorded'}")
    assert missing == []


def test_another_organization_reaches_no_ai_record_by_id(two_orgs):
    admin, other = two_orgs["admin"], two_orgs["other"]
    project_id = two_orgs["project_id"]
    report = _run(admin, admin.post(f"{API}/ai/status-reports", json={"project_id": project_id}))
    defect = admin.post(
        f"{API}/defects",
        json={
            "project_id": project_id,
            "title": "Renewal premium payment fails at checkout",
            "severity": "Low",
            "priority": "Low",
            "description": "x",
        },
    ).json()["data"]
    analysis = _run(admin, admin.post(f"{API}/ai/defects/{defect['id']}/analyze"))
    approval = admin.post(
        f"{API}/ai/approvals",
        json={
            "execution_id": analysis["id"],
            "fields": [analysis["result"]["suggested_changes"][0]["field"]],
        },
    ).json()["data"]
    me = admin.get(f"{API}/auth/me").json()["data"]["user_id"]
    schedule = admin.post(
        f"{API}/ai/report-schedules",
        json={"project_id": project_id, "name": "Daily", "cadence": "daily", "recipient_ids": [me]},
    ).json()["data"]
    source = admin.post(
        f"{API}/ai/knowledge/sources",
        files={"file": ("wording.txt", b"Section 1. Cover.\nThe policy covers own damage.\n")},
        data={"doc_type": "policy_wording", "title": "Wording"},
    ).json()["data"]
    _drain_jobs()

    attempts = [
        other.get(f"{API}/ai/executions/{report['id']}"),
        other.post(f"{API}/ai/executions/{report['id']}/cancel"),
        other.put(f"{API}/ai/executions/{report['id']}/feedback", json={"rating": "helpful"}),
        other.post(f"{API}/ai/approvals/{approval['id']}/approve", json={}),
        other.post(f"{API}/ai/approvals/{approval['id']}/reject", json={}),
        other.post(f"{API}/ai/approvals/{approval['id']}/withdraw"),
        other.patch(f"{API}/ai/report-schedules/{schedule['id']}", json={"enabled": False}),
        other.delete(f"{API}/ai/report-schedules/{schedule['id']}"),
        other.get(f"{API}/ai/knowledge/sources/{source['id']}"),
        other.post(f"{API}/ai/defects/{defect['id']}/analyze"),
        other.post(f"{API}/ai/status-reports", json={"project_id": project_id}),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts), [
        (r.request.method, r.request.url.path, r.status_code) for r in attempts
    ]
    listed = [
        other.get(f"{API}/ai/executions").json()["data"],
        other.get(f"{API}/ai/approvals?status=all").json()["data"],
        other.get(f"{API}/ai/report-schedules").json()["data"],
    ]
    assert all(not (items.get("items") if isinstance(items, dict) else items) for items in listed)
    assert other.get(f"{API}/ai/analytics").json()["data"]["totals"]["runs"] == 0


def test_no_typed_or_record_text_reaches_ai_audit_metadata(two_orgs):
    admin, manager = two_orgs["admin"], two_orgs["manager"]
    project_id = two_orgs["project_id"]
    _run(
        admin,
        admin.post(f"{API}/ai/assistant/query", json={"question": "Is Jane Doe's claim covered?"}),
    )
    report = _run(admin, admin.post(f"{API}/ai/status-reports", json={"project_id": project_id}))
    admin.put(
        f"{API}/ai/executions/{report['id']}/feedback",
        json={"rating": "not_helpful", "reason": "other", "comment": "Jane's renewal is wrong"},
    )
    defect = admin.post(
        f"{API}/defects",
        json={
            "project_id": project_id,
            "title": "Jane Doe cannot renew vehicle MH-01-AB-1234",
            "severity": "Low",
            "priority": "Low",
            "description": "Customer Jane Doe sees an error for MH-01-AB-1234.",
        },
    ).json()["data"]
    analysis = _run(admin, admin.post(f"{API}/ai/defects/{defect['id']}/analyze"))
    changes = analysis["result"]["suggested_changes"]
    if changes:
        approval = admin.post(
            f"{API}/ai/approvals",
            json={"execution_id": analysis["id"], "fields": [changes[0]["field"]]},
        ).json()["data"]
        manager.post(f"{API}/ai/approvals/{approval['id']}/reject", json={"note": "Ask Jane first"})

    db = SessionLocal()
    try:
        set_tenant_context(db, two_orgs["tenant_id"])
        events = db.execute(
            text("SELECT action, metadata::text FROM audit_logs WHERE action LIKE 'ai.%'")
        ).all()
    finally:
        db.close()
    actions = {action for action, _ in events}
    assert {"ai.feedback.recorded", "ai.defect_analyzed", "ai.status_report_written"} <= actions
    leaked = [(action, word) for action, meta in events for word in PLANTED if word in (meta or "")]
    assert leaked == []
