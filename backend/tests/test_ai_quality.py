"""Phase 6 (ADR-234): feedback on AI results, AI analytics and baselines, retention that keeps
review intact, the validation document purge, erasure of AI free text, and report recipients
opening their reports. Against a scripted model."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import SessionLocal, set_tenant_context
from app.models.ai_platform import AIEvalRun
from app.services import job_service
from app.services.ai import executions as execution_service
from app.services.ai import knowledge as knowledge_service
from app.services.ai import report_schedules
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


@pytest.fixture
def org(client: TestClient, platform_admin: dict, monkeypatch) -> dict:
    tenant_id = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    enable_ai(client)
    project = create_project(client)
    manager_id = add_user(client, "manager@horizon.com", role="manager", name="Mia Manager")
    patch_provider(monkeypatch, FakeProvider())
    return {
        "tenant_id": tenant_id,
        "project_id": project["id"],
        "admin": client,
        "manager": client_for(client, tenant_id, "manager@horizon.com"),
        "manager_id": manager_id,
    }


def sql(org: dict, statement: str, **params) -> list:
    db = SessionLocal()
    try:
        set_tenant_context(db, org["tenant_id"])
        result = db.execute(text(statement), params)
        rows = result.fetchall() if result.returns_rows else []
        db.commit()
        return rows
    finally:
        db.close()


def report(org: dict, client: TestClient | None = None) -> dict:
    client = client or org["admin"]
    started = client.post(f"{API}/ai/status-reports", json={"project_id": org["project_id"]})
    assert started.status_code == 202, started.text
    drain_ai_jobs()
    detail = client.get(f"{API}/ai/executions/{started.json()['data']['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()["data"]


def drain_jobs() -> None:
    db = SessionLocal()
    try:
        while job_service.run_once(db, exclude_types=job_service.AI_JOB_TYPES):
            pass
    finally:
        db.close()


def rate(client: TestClient, execution_id: str, **body):
    return client.put(f"{API}/ai/executions/{execution_id}/feedback", json=body)


# --- feedback -------------------------------------------------------------------------------


def test_a_person_rates_a_result_changes_the_rating_and_removes_it(org):
    admin = org["admin"]
    run = report(org)
    assert run["my_feedback"] is None

    first = rate(admin, run["id"], rating="helpful")
    assert first.status_code == 200, first.text
    assert first.json()["data"]["rating"] == "helpful"
    changed = rate(
        admin, run["id"], rating="not_helpful", reason="made_up", comment="  Wrong figures  "
    )
    assert changed.status_code == 200, changed.text
    detail = admin.get(f"{API}/ai/executions/{run['id']}").json()["data"]
    assert detail["my_feedback"]["rating"] == "not_helpful"
    assert detail["my_feedback"]["reason"] == "made_up"
    assert detail["my_feedback"]["comment"] == "Wrong figures"
    assert sql(org, "SELECT count(*) FROM ai_feedback")[0][0] == 1

    assert rate(admin, run["id"], rating="helpful", reason="wrong").status_code == 422
    assert rate(admin, run["id"], rating="meh").status_code == 422
    assert rate(admin, run["id"], rating="helpful", comment="x" * 1001).status_code == 422

    events = sql(
        org,
        "SELECT metadata FROM audit_logs WHERE action = 'ai.feedback.recorded' ORDER BY created_at",
    )
    assert [e[0]["rating"] for e in events] == ["helpful", "not_helpful"]
    assert all("comment" not in e[0] and "Wrong figures" not in str(e[0]) for e in events)

    assert admin.delete(f"{API}/ai/executions/{run['id']}/feedback").status_code == 204
    assert admin.get(f"{API}/ai/executions/{run['id']}").json()["data"]["my_feedback"] is None
    assert admin.delete(f"{API}/ai/executions/{run['id']}/feedback").status_code == 204


def test_only_a_finished_run_the_caller_can_open_is_rated(org):
    admin, manager = org["admin"], org["manager"]
    queued = admin.post(f"{API}/ai/status-reports", json={"project_id": org["project_id"]})
    run_id = queued.json()["data"]["id"]
    refused = rate(admin, run_id, rating="helpful")
    assert refused.status_code == 409, refused.text
    drain_ai_jobs()
    assert rate(manager, run_id, rating="helpful").status_code == 404
    assert rate(admin, run_id, rating="helpful").status_code == 200


def test_report_recipients_open_and_rate_their_report_and_nobody_else(org):
    admin, manager = org["admin"], org["manager"]
    outsider_id = add_user(admin, "outsider@horizon.com", role="tester", name="Otto Outsider")
    created = admin.post(
        f"{API}/ai/report-schedules",
        json={
            "project_id": org["project_id"],
            "name": "Daily status",
            "cadence": "daily",
            "recipient_ids": [org["manager_id"], outsider_id],
        },
    )
    assert created.status_code == 201, created.text
    db = SessionLocal()
    try:
        assert report_schedules.run_due(db) == 1
    finally:
        db.close()
    drain_ai_jobs()
    run_id = admin.get(f"{API}/ai/report-schedules").json()["data"][0]["last_execution_id"]

    opened = manager.get(f"{API}/ai/executions/{run_id}")
    assert opened.status_code == 200, opened.text
    assert opened.json()["data"]["capability"] == "qa_status_report"
    assert rate(manager, run_id, rating="helpful").status_code == 200

    outsider = client_for(admin, org["tenant_id"], "outsider@horizon.com")
    assert outsider.get(f"{API}/ai/executions/{run_id}").status_code == 404
    # Taken off the list, the manager no longer opens it.
    sid = created.json()["data"]["id"]
    me = admin.get(f"{API}/auth/me").json()["data"]["user_id"]
    admin.patch(f"{API}/ai/report-schedules/{sid}", json={"recipient_ids": [me]})
    assert manager.get(f"{API}/ai/executions/{run_id}").status_code == 404


# --- analytics and baselines ---------------------------------------------------------------


def test_analytics_figures_for_managers_of_ai(org):
    admin, manager = org["admin"], org["manager"]
    run = report(org)
    report(org)
    rate(admin, run["id"], rating="not_helpful", reason="incomplete", comment="secret words")

    assert manager.get(f"{API}/ai/analytics").status_code == 403
    assert admin.get(f"{API}/ai/analytics?days=15").status_code == 422
    response = admin.get(f"{API}/ai/analytics?days=7")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["days"] == 7
    assert data["totals"]["runs"] == 2
    row = next(r for r in data["capabilities"] if r["capability"] == "qa_status_report")
    assert row["agent"] == "qa_copilot"
    assert row["capability_name"]
    assert row["runs"] == 2
    assert row["success_rate"] == 1.0
    assert row["median_seconds"] is not None and row["p90_seconds"] is not None
    assert row["model_calls_per_run"] == 1.0
    assert row["tokens_per_run"] > 0
    assert (row["helpful"], row["not_helpful"], row["helpful_rate"]) == (0, 1, 0.0)
    assert row["top_reasons"] == ["incomplete"]
    assert row["baseline"] is None
    assert data["versions"][0]["agent"] == "qa_copilot" and data["versions"][0]["runs"] == 2
    assert "secret words" not in str(data)


def test_the_latest_baseline_is_shown_beside_real_use_and_cannot_be_changed(org):
    admin = org["admin"]
    report(org)
    db = SessionLocal()
    try:
        for when, value in ((datetime.now(UTC) - timedelta(days=3), 0.5), (datetime.now(UTC), 1.0)):
            db.add(
                AIEvalRun(
                    suite="copilot",
                    agent_key="qa_copilot",
                    agent_version="1.1.0",
                    capability="qa_status_report",
                    model="qwen3:4b",
                    cases=2,
                    metrics=[{"key": "reports_kept", "label": "Kept", "value": value}],
                    run_at=when,
                )
            )
        db.add(
            AIEvalRun(
                suite="brd",
                agent_key="test_architect",
                capability="brd_to_drafts",
                model="qwen3:4b",
                cases=5,
                metrics=[],
            )
        )
        db.commit()
        with pytest.raises(Exception, match="permission denied"):
            db.execute(text("UPDATE ai_eval_runs SET cases = 0"))
        db.rollback()
        with pytest.raises(Exception, match="permission denied"):
            db.execute(text("DELETE FROM ai_eval_runs"))
        db.rollback()
    finally:
        db.close()
    data = admin.get(f"{API}/ai/analytics").json()["data"]
    row = next(r for r in data["capabilities"] if r["capability"] == "qa_status_report")
    assert row["baseline"]["metrics"][0]["value"] == 1.0
    assert [b["capability"] for b in data["baselines_without_use"]] == ["brd_to_drafts"]


# --- retention -------------------------------------------------------------------------------


def test_the_run_purge_keeps_runs_awaiting_review_and_the_ratings_of_purged_runs(org):
    admin = org["admin"]
    old = report(org)
    rate(admin, old["id"], rating="helpful")
    defect = admin.post(
        f"{API}/defects",
        json={
            "project_id": org["project_id"],
            "title": "Renewal premium payment fails at checkout",
            "severity": "Low",
            "priority": "Low",
            "description": "x",
        },
    ).json()["data"]
    started = admin.post(f"{API}/ai/defects/{defect['id']}/analyze")
    drain_ai_jobs()
    analysis = admin.get(f"{API}/ai/executions/{started.json()['data']['id']}").json()["data"]
    fields = [c["field"] for c in analysis["result"]["suggested_changes"]]
    assert fields, analysis["result"]
    pending = admin.post(
        f"{API}/ai/approvals", json={"execution_id": analysis["id"], "fields": fields[:1]}
    )
    assert pending.status_code == 201, pending.text
    long_ago = datetime.now(UTC) - timedelta(days=400)
    sql(org, "UPDATE ai_executions SET finished_at = :t, created_at = :t", t=long_ago)

    db = SessionLocal()
    try:
        assert execution_service.purge_old_executions(db) == 1
    finally:
        db.close()
    assert admin.get(f"{API}/ai/executions/{old['id']}").status_code == 404
    assert admin.get(f"{API}/ai/executions/{analysis['id']}").status_code == 200
    kept = sql(org, "SELECT execution_id, capability, rating FROM ai_feedback")
    assert kept == [(None, "qa_status_report", "helpful")]

    admin.post(f"{API}/ai/approvals/{pending.json()['data']['id']}/reject", json={})
    db = SessionLocal()
    try:
        assert execution_service.purge_old_executions(db) == 1
    finally:
        db.close()


def test_documents_to_validate_are_purged_after_the_retention_period(org, monkeypatch):
    admin = org["admin"]

    def upload(name: str, doc_type: str) -> dict:
        response = admin.post(
            f"{API}/ai/knowledge/sources",
            files={"file": (name, b"Policy number: P-1\nInsured name: Jane Doe\n")},
            data={"doc_type": doc_type, "title": name},
        )
        assert response.status_code == 201, response.text
        return response.json()["data"]

    quotation = upload("quote.txt", "quotation")
    fresh = upload("fresh-quote.txt", "quotation")
    wording = upload("wording.txt", "policy_wording")
    drain_jobs()
    old = datetime.now(UTC) - timedelta(days=31)
    sql(
        org,
        "UPDATE ai_knowledge_sources SET created_at = :t WHERE id IN (:a, :b)",
        t=old,
        a=quotation["id"],
        b=wording["id"],
    )

    db = SessionLocal()
    try:
        assert knowledge_service.purge_validation_documents(db) == 1
    finally:
        db.close()
    remaining = {r[0] for r in sql(org, "SELECT id::text FROM ai_knowledge_sources")}
    assert remaining == {fresh["id"], wording["id"]}
    event = sql(org, "SELECT metadata FROM audit_logs WHERE action = 'ai.knowledge.purged'")
    assert event[0][0] == {"documents": 1, "retention_days": 30}

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ai_validation_doc_retention_days", 0)
    sql(org, "UPDATE ai_knowledge_sources SET created_at = :t", t=old)
    db = SessionLocal()
    try:
        assert knowledge_service.purge_validation_documents(db) == 0
    finally:
        db.close()


# --- erasure ---------------------------------------------------------------------------------


def test_erasing_a_user_clears_their_ai_free_text(org):
    admin, manager = org["admin"], org["manager"]
    run = report(org, manager)
    assert (
        rate(manager, run["id"], rating="not_helpful", comment="Jane's account").status_code == 200
    )
    defect = admin.post(
        f"{API}/defects",
        json={
            "project_id": org["project_id"],
            "title": "Renewal premium payment fails at checkout",
            "severity": "Low",
            "priority": "Low",
            "description": "x",
        },
    ).json()["data"]
    started = admin.post(f"{API}/ai/defects/{defect['id']}/analyze")
    drain_ai_jobs()
    analysis = admin.get(f"{API}/ai/executions/{started.json()['data']['id']}").json()["data"]
    field = analysis["result"]["suggested_changes"][0]["field"]
    approval = admin.post(
        f"{API}/ai/approvals", json={"execution_id": analysis["id"], "fields": [field]}
    ).json()["data"]
    rejected = manager.post(
        f"{API}/ai/approvals/{approval['id']}/reject", json={"note": "Ask Jane first"}
    )
    assert rejected.status_code == 200, rejected.text
    schedule = admin.post(
        f"{API}/ai/report-schedules",
        json={
            "project_id": org["project_id"],
            "name": "Daily",
            "cadence": "daily",
            "recipient_ids": [org["manager_id"]],
        },
    ).json()["data"]

    preview = admin.post(
        f"{API}/users/{org['manager_id']}/erase",
        json={"confirm_email": "manager@horizon.com", "dry_run": True},
    ).json()["data"]["changes"]
    assert preview["ai_feedback_comments_cleared"] == 1
    assert preview["ai_approval_notes_cleared"] == 1
    assert preview["ai_report_recipients_removed"] == 1
    erased = admin.post(
        f"{API}/users/{org['manager_id']}/erase",
        json={"confirm_email": "manager@horizon.com", "dry_run": False},
    )
    assert erased.status_code == 200, erased.text

    assert sql(org, "SELECT rating, comment FROM ai_feedback") == [("not_helpful", None)]
    assert sql(org, "SELECT status, note FROM ai_approvals") == [("rejected", None)]
    paused = sql(org, "SELECT enabled FROM ai_report_schedules WHERE id = :id", id=schedule["id"])
    assert paused == [(False,)]
    with pytest.raises(Exception, match="already been decided"):
        sql(org, "UPDATE ai_approvals SET note = 'back again'")
