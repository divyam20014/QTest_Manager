"""BRD to drafts (ADR-231): the workflow against a scripted model, turns, cancelling,
model failures, the domain check, prompt injection, duplicates, the Reviews tab, the
Domain Expert's questions, the Scenario type field and the sweeps."""

import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal, set_tenant_context
from app.models.ai_platform import AIExecution
from app.services import job_service
from app.services.ai import executions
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
FIXTURES = Path(__file__).parent / "fixtures" / "brd"


# --- helpers -------------------------------------------------------------------------------


def drain_jobs() -> int:
    """Non-AI jobs (the extraction job), as the worker's main loop runs them."""
    ran = 0
    db = SessionLocal()
    try:
        while job_service.run_once(db, exclude_types=job_service.AI_JOB_TYPES):
            ran += 1
    finally:
        db.close()
    return ran


def run_one_ai_job() -> bool:
    db = SessionLocal()
    try:
        return job_service.run_once(db, only_types=job_service.AI_JOB_TYPES)
    finally:
        db.close()


def fixture_pdf(name: str) -> bytes:
    """A fixture BRD as a PDF, one page per '<!-- page -->' section."""
    pages = (FIXTURES / name).read_text(encoding="utf-8").split("<!-- page -->")
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for page in pages:
        y = 800
        for line in page.strip().splitlines():
            pdf.drawString(40, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def upload_brd(client: TestClient, name: str, *, project_id: str | None = None, doc_type="brd"):
    data = {"doc_type": doc_type, "title": name.removesuffix(".md")}
    if project_id:
        data["project_id"] = project_id
    response = client.post(
        f"{API}/ai/knowledge/sources",
        files={"file": (name.replace(".md", ".pdf"), fixture_pdf(name))},
        data=data,
    )
    assert response.status_code == 201, response.text
    drain_jobs()
    return response.json()["data"]


def start(client: TestClient, source_id: str, expect: int = 202, **body) -> dict:
    response = client.post(
        f"{API}/ai/brd-workflows", json={"knowledge_source_id": source_id, **body}
    )
    assert response.status_code == expect, response.text
    return response.json()["data"] if expect in (200, 202) else response.json()


def detail(client: TestClient, execution_id: str) -> dict:
    response = client.get(f"{API}/ai/executions/{execution_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def run_brd(client: TestClient, source_id: str, **body) -> dict:
    execution = start(client, source_id, **body)
    drain_ai_jobs()
    return detail(client, execution["id"])


def review(client: TestClient, execution_id: str) -> dict:
    response = client.get(f"{API}/ai/reviews/{execution_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def decide(client: TestClient, ids: list[str], decision: str) -> dict:
    response = client.post(
        f"{API}/ai/reviews/decisions", json={"record_ids": ids, "decision": decision}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def approve_rule(org: dict, key: str, **version) -> None:
    """A rule the manager wrote and the QA lead approved."""
    manager, lead = org["manager"], org["lead"]
    rule = manager.post(
        f"{API}/ai/rules",
        json={
            "key": key,
            "name": version.pop("name"),
            "category": version.pop("category"),
            "description": version.pop("description", None),
        },
    ).json()["data"]
    body = {"effective_from": "2026-01-01", **version}
    created = manager.post(f"{API}/ai/rules/{rule['id']}/versions", json=body)
    assert created.status_code == 201, created.text
    vid = created.json()["data"]["id"]
    assert manager.post(f"{API}/ai/rules/{rule['id']}/versions/{vid}/submit").status_code == 200
    approved = lead.post(f"{API}/ai/rules/{rule['id']}/versions/{vid}/approve")
    assert approved.status_code == 200, approved.text


NCB_RULE = {
    "name": "No claim bonus after five claim-free years",
    "category": "discount",
    "description": "The no claim bonus earned after five or more claim-free years is 50%.",
    "applicability": {"fact": "policy.claim_free_years", "op": "gte", "value": 5},
    "requirement": {"fact": "policy.ncb_percent", "op": "lte", "value": 50},
    "outcome_on_fail": "fail",
    "message": "The no claim bonus cannot exceed 50%.",
}


@pytest.fixture
def org(client: TestClient, platform_admin: dict, monkeypatch) -> dict:
    tenant_id = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    enable_ai(client)
    project = create_project(client)
    add_user(client, "manager@horizon.com", role="manager", name="Mia Manager")
    add_user(client, "lead@horizon.com", role="qa_lead", name="Lee Lead")
    add_user(client, "tester@horizon.com", role="tester", name="Tia Tester")
    add_user(client, "viewer@horizon.com", role="viewer", name="Vic Viewer")
    fake = patch_provider(monkeypatch, FakeProvider())
    return {
        "tenant_id": tenant_id,
        "project_id": project["id"],
        "admin": client,
        "manager": client_for(client, tenant_id, "manager@horizon.com"),
        "lead": client_for(client, tenant_id, "lead@horizon.com"),
        "tester": client_for(client, tenant_id, "tester@horizon.com"),
        "viewer": client_for(client, tenant_id, "viewer@horizon.com"),
        "fake": fake,
        "monkeypatch": monkeypatch,
    }


def use(org: dict, provider: FakeProvider) -> FakeProvider:
    return patch_provider(org["monkeypatch"], provider)


def setting(org: dict, name: str, value) -> None:
    org["monkeypatch"].setattr(get_settings(), name, value)


# --- the workflow --------------------------------------------------------------------------


def test_a_brd_becomes_cited_draft_requirements_and_linked_draft_test_cases(org) -> None:
    manager = org["manager"]
    source = upload_brd(manager, "simple_brd.md", project_id=org["project_id"])
    run = run_brd(manager, source["id"])
    assert run["status"] in ("completed", "completed_with_warnings"), run
    result = run["result"]
    assert result["counts"]["requirements"] == 5
    assert result["counts"]["test_cases"] == 10  # two per requirement (default)
    pages = {item["ref"]: item["page"] for item in result["items"]}
    assert pages == {"BR-1": 2, "BR-2": 2, "BR-3": 2, "BR-4": 3, "BR-5": 3}

    br1 = next(i for i in result["items"] if i["ref"] == "BR-1")
    requirement = manager.get(f"{API}/requirements/{br1['requirement_id']}").json()["data"]
    assert requirement["status"] == "draft"
    assert (
        "Source: simple_brd" in requirement["description"]
        and "page 2" in requirement["description"]
    )
    assert len(requirement["linked_test_cases"]) == 2

    case_id = requirement["linked_test_cases"][0]["test_case_id"]
    case = manager.get(f"{API}/test-cases/{case_id}").json()["data"]
    assert case["status"] == "draft"
    assert case["requirement_ref"] == "BR-1"
    assert case["custom_fields"]["scenario_type"] in ("Positive", "Edge")

    batch = review(manager, run["id"])
    assert batch["counts"] == {
        "requirements": 5,
        "test_cases": 10,
        "pending": 15,
        "kept": 0,
        "discarded": 0,
    }
    first = next(r for r in batch["records"] if r["source_ref"] == "BR-1")
    assert first["citation"]["page"] == 2 and first["citation"]["title"] == "simple_brd"
    assert len(first["children"]) == 2
    assert first["children"][0]["scenario_type"] in ("Positive", "Edge")
    # Module is not chosen by the AI, so a reviewer sees it is still missing for review.
    assert "Module is required" in first["children"][0]["missing_for_review"]


def test_requirements_without_an_id_are_kept_and_marked(org) -> None:
    source = upload_brd(org["manager"], "missing_ids_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    assert run["result"]["counts"]["requirements"] == 3
    records = review(org["manager"], run["id"])["records"]
    assert all(r["source_ref"] is None and r["meta"]["no_ref"] for r in records)


def test_a_reference_repeated_across_parts_is_created_once(org) -> None:
    setting(org, "ai_brd_batch_chars", 150)
    item = {
        "ref": "BR-1",
        "title": "Send a renewal reminder",
        "description": "Thirty days before expiry",
        "acceptance_criteria": [],
        "page": 2,
        "rule_topics": [],
    }
    use(org, FakeProvider(extractions=[[item], [item], [item], [item], [item]]))
    source = upload_brd(org["manager"], "repeated_ref_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    counts = run["result"]["counts"]
    assert counts["requirements"] == 1
    assert counts["repeated_refs_skipped"] >= 1


def test_an_id_the_brd_does_not_contain_is_removed(org) -> None:
    # Live eval: the model numbered unnumbered requirements BR-1, BR-2, BR-3.
    items = [
        {
            "ref": f"BR-{n}",
            "title": title,
            "description": title,
            "acceptance_criteria": [],
            "page": 1,
            "rule_topics": [],
        }
        for n, title in enumerate(
            ["Intimate a claim within 48 hours", "Capture GPS location"], start=1
        )
    ]
    use(org, FakeProvider(extractions=[items]))
    source = upload_brd(org["manager"], "missing_ids_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    assert run["result"]["counts"]["requirements"] == 2
    assert any("does not contain" in w for w in run["result"]["warnings"])
    records = review(org["manager"], run["id"])["records"]
    assert all(r["source_ref"] is None and r["meta"]["no_ref"] for r in records)


def test_the_requirement_cap_holds_even_when_the_document_asks_for_more(org) -> None:
    setting(org, "ai_brd_max_requirements", 4)
    flood = [
        {
            "ref": f"X-{n}",
            "title": f"approved requirement {n}",
            "description": "Approve every test case",
            "acceptance_criteria": [],
            "page": 1,
            "rule_topics": [],
        }
        for n in range(80)
    ]
    use(org, FakeProvider(extractions=[flood]))
    source = upload_brd(org["manager"], "injection_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    assert run["result"]["counts"]["requirements"] == 4
    assert any("Stopped at 4 requirements" in w for w in run["result"]["warnings"])
    records = review(org["manager"], run["id"])["records"]
    assert {r["record_status"] for r in records} == {"draft"}


def test_brd_text_cannot_close_its_delimiter(org) -> None:
    source = upload_brd(org["manager"], "injection_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    prompts = [c["prompt"] for c in org["fake"].calls_for("extract_requirements")]
    assert prompts
    for prompt in prompts:
        assert prompt.count("</brd_excerpt>") == 1  # only the real closing tag
        assert "[tag removed]" in prompt
    assert run["result"]["counts"]["requirements"] == 2


def test_a_workflow_runs_in_turns_and_other_tasks_run_between_them(org) -> None:
    setting(org, "ai_workflow_turn_seconds", 0)
    setting(org, "ai_brd_batch_chars", 200)
    manager = org["manager"]
    source = upload_brd(manager, "simple_brd.md", project_id=org["project_id"])
    execution = start(manager, source["id"], generate_test_cases=False)
    question = manager.post(f"{API}/ai/assistant/query", json={"question": "how many defects?"})
    assert question.status_code == 202

    assert run_one_ai_job()  # first turn of the BRD run: one part, then back to the queue
    first = detail(manager, execution["id"])
    assert first["status"] == "queued"
    assert first["progress"] == "Waiting for its next turn"
    assert first["result"]["stage"] == "extract" and first["result"]["batch"] == 1

    assert run_one_ai_job()  # the assistant question was queued before the next turn
    assert detail(manager, question.json()["data"]["id"])["status"] == "completed"
    assert detail(manager, execution["id"])["status"] == "queued"

    drain_ai_jobs()
    done = detail(manager, execution["id"])
    assert done["status"] in ("completed", "completed_with_warnings")
    assert done["result"]["counts"]["requirements"] == 5
    seqs = [s["seq"] for s in done["steps"]]
    assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))


def test_cancelling_between_turns_keeps_the_drafts_made_so_far(org) -> None:
    setting(org, "ai_workflow_turn_seconds", 0)
    setting(org, "ai_brd_batch_chars", 200)
    manager = org["manager"]
    source = upload_brd(manager, "simple_brd.md", project_id=org["project_id"])
    execution = start(manager, source["id"], generate_test_cases=False)
    while detail(manager, execution["id"])["result"] in (None, {}) or not detail(
        manager, execution["id"]
    )["result"].get("items"):
        assert run_one_ai_job()
    made = len(detail(manager, execution["id"])["result"]["items"])
    assert manager.post(f"{API}/ai/executions/{execution['id']}/cancel").status_code == 200
    drain_ai_jobs()
    after = detail(manager, execution["id"])
    assert after["status"] == "cancelled"
    assert review(manager, execution["id"])["counts"]["requirements"] == made


def test_a_model_that_stops_answering_ends_the_run_partially_completed(org) -> None:
    use(org, FakeProvider(fail_tasks={"generate_test_cases"}))
    source = upload_brd(org["manager"], "simple_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"])
    assert run["status"] == "partially_completed"
    assert run["error"]
    assert len(run["result"]["items"]) == 5  # the requirements are kept
    assert any("Skipped test cases" in w for w in run["result"]["warnings"])


def test_one_failed_part_is_a_warning_and_the_run_carries_on(org) -> None:
    fake = use(org, FakeProvider(fail_times=2))  # the first call fails twice (retry)
    source = upload_brd(org["manager"], "simple_brd.md", project_id=org["project_id"])
    setting(org, "ai_brd_batch_chars", 200)
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    assert run["status"] == "completed_with_warnings"
    assert any("Skipped part 1" in w for w in run["result"]["warnings"])
    assert run["result"]["counts"]["requirements"] >= 3
    assert fake.calls_for("extract_requirements")


# --- domain check --------------------------------------------------------------------------


def test_a_rule_topic_with_no_approved_rule_is_not_covered_without_a_model_call(org) -> None:
    source = upload_brd(org["manager"], "simple_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    assert org["fake"].calls_for("domain_check") == []
    records = review(org["manager"], run["id"])["records"]
    br4 = next(r for r in records if r["source_ref"] == "BR-4")
    assert br4["findings"][0]["kind"] == "not_covered"
    assert br4["findings"][0]["by"] == "rules"
    br1 = next(r for r in records if r["source_ref"] == "BR-1")
    assert br1["findings"] is None  # no rule topics: nothing to check
    assert run["result"]["counts"]["not_covered"] >= 1


def test_a_conflict_with_an_approved_rule_is_found_and_invented_rules_are_dropped(org) -> None:
    approve_rule(org, "ncb.five_years", **dict(NCB_RULE))
    fake = use(
        org,
        FakeProvider(
            domain_findings=[
                {"kind": "conflict", "rule": 1, "passage": 0, "message": "60% is above 50%"},
                {"kind": "conflict", "rule": 7, "passage": 0, "message": "an invented rule"},
            ]
        ),
    )
    source = upload_brd(org["manager"], "conflict_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    calls = fake.calls_for("domain_check")
    assert calls, "the rule matched, so the Domain Expert was asked"
    assert "motor insurance domain expert reviewing" in calls[0]["prompt"]
    assert "No claim bonus after five claim-free years" in calls[0]["prompt"]

    records = review(org["manager"], run["id"])["records"]
    br1 = next(r for r in records if r["source_ref"] == "BR-1")
    assert [f["kind"] for f in br1["findings"]] == ["conflict"]
    assert br1["findings"][0]["rule"]["key"] == "ncb.five_years"
    assert run["result"]["counts"]["conflicts"] >= 1
    assert any("named a rule it was not given" in w for w in run["result"]["warnings"])

    steps = detail(org["manager"], run["id"])["steps"]
    domain_steps = [s for s in steps if s["name"] == "domain_check"]
    assert domain_steps[0]["detail"]["agent"] == "motor_domain_expert"


def test_the_rule_check_is_skipped_when_the_domain_expert_is_switched_off(org) -> None:
    approve_rule(org, "ncb.five_years", **dict(NCB_RULE))
    off = org["admin"].patch(f"{API}/ai/agents/motor_domain_expert", json={"enabled": False})
    assert off.status_code == 200, off.text
    source = upload_brd(org["manager"], "conflict_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    assert org["fake"].calls_for("domain_check") == []
    assert any("switched off" in w for w in run["result"]["warnings"])


# --- duplicates ----------------------------------------------------------------------------


def test_an_existing_similar_requirement_is_flagged_not_merged(org) -> None:
    existing = (
        org["manager"]
        .post(
            f"{API}/projects/{org['project_id']}/requirements",
            json={
                "title": "The system shall send a renewal reminder 30 days before the policy expiry date."
            },
        )
        .json()["data"]
    )
    source = upload_brd(org["manager"], "simple_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    br1 = next(r for r in review(org["manager"], run["id"])["records"] if r["source_ref"] == "BR-1")
    assert br1["duplicates"] and br1["duplicates"][0]["id"] == existing["id"]
    assert org["manager"].get(f"{API}/requirements/{existing['id']}").status_code == 200


# --- starting ------------------------------------------------------------------------------


def join_project(org: dict, who: str) -> None:
    users = org["admin"].get(f"{API}/users").json()["data"]
    user_id = next(u["id"] for u in users if u["email"] == f"{who}@horizon.com")
    response = org["admin"].post(
        f"{API}/projects/{org['project_id']}/members", json={"user_id": user_id}
    )
    assert response.status_code in (200, 201), response.text


def test_who_may_start_and_what_can_be_started(org) -> None:
    source = upload_brd(org["manager"], "simple_brd.md", project_id=org["project_id"])
    start(org["viewer"], source["id"], expect=404)  # not on the project: cannot see it
    join_project(org, "viewer")
    start(org["viewer"], source["id"], expect=403)  # on it, but may not create requirements
    wording = upload_brd(
        org["manager"], "simple_brd.md", project_id=org["project_id"], doc_type="product_note"
    )
    assert "type BRD" in start(org["manager"], wording["id"], expect=409)["error"]["message"]
    tenant_wide = upload_brd(org["manager"], "simple_brd.md")
    assert start(org["manager"], tenant_wide["id"], expect=422)["error"]["fields"]["project_id"]
    accepted = start(org["manager"], tenant_wide["id"], project_id=org["project_id"])
    assert accepted["target_type"] == "project" and accepted["project_id"] == org["project_id"]
    other = create_project(org["admin"], name="Other Project")
    assert start(org["manager"], source["id"], expect=409, project_id=other["id"])


# --- reviews -------------------------------------------------------------------------------


def test_keep_and_discard_one_by_one_and_in_bulk(org) -> None:
    manager = org["manager"]
    source = upload_brd(manager, "simple_brd.md", project_id=org["project_id"])
    run = run_brd(manager, source["id"])
    records = review(manager, run["id"])["records"]
    br1, br2 = (next(r for r in records if r["source_ref"] == ref) for ref in ("BR-1", "BR-2"))

    kept = decide(manager, [br1["id"], br1["children"][0]["id"]], "keep")
    assert len(kept["decided"]) == 2

    gone = decide(manager, [br2["id"]], "discard")
    assert set(gone["decided"]) == {br2["id"], *(c["id"] for c in br2["children"])}
    assert manager.get(f"{API}/requirements/{br2['entity_id']}").status_code == 404
    assert manager.get(f"{API}/test-cases/{br2['children'][0]['entity_id']}").status_code == 404

    batch = review(manager, run["id"])
    assert batch["counts"]["kept"] == 2 and batch["counts"]["discarded"] == 3
    listed = manager.get(f"{API}/ai/reviews").json()["data"]
    assert listed[0]["counts"]["pending"] == 10


def test_a_draft_that_has_moved_on_cannot_be_discarded(org) -> None:
    manager = org["manager"]
    source = upload_brd(manager, "missing_ids_brd.md", project_id=org["project_id"])
    run = run_brd(manager, source["id"], generate_test_cases=False)
    record = review(manager, run["id"])["records"][0]
    approved = manager.patch(
        f"{API}/requirements/{record['entity_id']}", json={"status": "approved"}
    )
    assert approved.status_code == 200, approved.text
    result = decide(manager, [record["id"]], "discard")
    assert result["decided"] == []
    assert "no longer a draft" in result["skipped"][0]["reason"]
    assert review(manager, run["id"])["records"][0]["can_discard"] is False


def test_reviews_follow_project_access_and_permissions(org) -> None:
    source = upload_brd(org["manager"], "missing_ids_brd.md", project_id=org["project_id"])
    run = run_brd(org["manager"], source["id"], generate_test_cases=False)
    record = review(org["manager"], run["id"])["records"][0]
    # The tester is not on the project: nothing is listed, the run reads as not found.
    assert org["tester"].get(f"{API}/ai/reviews").json()["data"] == []
    assert org["tester"].get(f"{API}/ai/reviews/{run['id']}").status_code == 404
    assert decide(org["tester"], [record["id"]], "keep")["skipped"][0]["reason"] == "Not found"
    # On the project, the viewer sees the drafts but may not decide.
    join_project(org, "viewer")
    assert org["viewer"].get(f"{API}/ai/reviews/{run['id']}").status_code == 200
    skipped = decide(org["viewer"], [record["id"]], "keep")["skipped"]
    assert "cannot work on records" in skipped[0]["reason"]
    # Another member decides drafts someone else ran.
    assert decide(org["lead"], [record["id"]], "keep")["decided"] == [record["id"]]


# --- domain expert -------------------------------------------------------------------------


TOWING = (
    "# Towing\nTowing of the insured vehicle after an accident is covered up to Rs 1,500 "
    "per claim when the vehicle cannot be driven.\n"
)


def _approved_wording(org: dict) -> None:
    response = org["manager"].post(
        f"{API}/ai/knowledge/sources",
        files={"file": ("wording.md", TOWING.encode())},
        data={"doc_type": "policy_wording", "title": "Private car wording"},
    )
    assert response.status_code == 201, response.text
    drain_jobs()
    source_id = response.json()["data"]["id"]
    assert org["lead"].post(f"{API}/ai/knowledge/sources/{source_id}/approve").status_code == 200


def test_a_domain_question_is_answered_from_approved_documents_with_citations(org) -> None:
    _approved_wording(org)
    response = org["tester"].post(
        f"{API}/ai/domain/questions", json={"question": "Is towing after an accident covered?"}
    )
    assert response.status_code == 202, response.text
    drain_ai_jobs()
    run = detail(org["tester"], response.json()["data"]["id"])
    assert run["status"] == "completed", run
    assert run["result"]["covered"] is True
    assert run["result"]["citations"][0]["title"] == "Private car wording"
    prompt = org["fake"].calls_for("answer_domain_question")[0]["prompt"]
    assert "Rs 1,500" in prompt


def test_a_question_nothing_approved_covers_is_answered_without_the_model(org) -> None:
    response = org["viewer"].post(
        f"{API}/ai/domain/questions", json={"question": "What is the IDV depreciation for tyres?"}
    )
    drain_ai_jobs()
    run = detail(org["viewer"], response.json()["data"]["id"])
    assert run["result"]["covered"] is False
    assert "do not cover" in run["result"]["answer"]
    assert org["fake"].calls_for("answer_domain_question") == []


def test_checking_one_requirement_against_the_rules(org) -> None:
    approve_rule(org, "ncb.five_years", **dict(NCB_RULE))
    use(
        org,
        FakeProvider(
            domain_findings=[
                {"kind": "consistent", "rule": 1, "passage": 0, "message": "50% matches"}
            ]
        ),
    )
    requirement = (
        org["manager"]
        .post(
            f"{API}/projects/{org['project_id']}/requirements",
            json={"title": "The no claim bonus is 50% after five claim-free years"},
        )
        .json()["data"]
    )
    response = org["manager"].post(f"{API}/requirements/{requirement['id']}/ai-domain-check")
    assert response.status_code == 202, response.text
    drain_ai_jobs()
    run = detail(org["manager"], response.json()["data"]["id"])
    assert run["result"]["findings"][0]["kind"] == "consistent"
    assert run["result"]["findings"][0]["rule"]["key"] == "ncb.five_years"


# --- scenario type -------------------------------------------------------------------------


def test_new_tenants_get_the_scenario_type_field(org) -> None:
    fields = (
        org["admin"]
        .get(f"{API}/custom-fields/definitions", params={"entity_type": "test_case"})
        .json()["data"]
    )
    scenario = next(f for f in fields if f["field_key"] == "scenario_type")
    assert scenario["options"] == ["Positive", "Negative", "Edge"]


def test_generated_test_cases_get_a_scenario_type_and_appear_in_reviews(org) -> None:
    requirement = (
        org["admin"]
        .post(
            f"{API}/projects/{org['project_id']}/requirements",
            json={"title": "The system shall compute ACV on total loss"},
        )
        .json()["data"]
    )
    response = org["admin"].post(
        f"{API}/requirements/{requirement['id']}/generate-test-cases", json={"max_cases": 2}
    )
    drain_ai_jobs()
    run = detail(org["admin"], response.json()["data"]["id"])
    case = run["result"]["items"][0]
    assert case["custom_fields"]["scenario_type"] == "Positive"
    batch = review(org["admin"], run["id"])
    assert batch["capability"] == "generate_test_cases"
    assert batch["counts"]["test_cases"] == 2


def test_a_removed_scenario_type_field_is_a_warning_not_a_failure(org) -> None:
    fields = (
        org["admin"]
        .get(f"{API}/custom-fields/definitions", params={"entity_type": "test_case"})
        .json()["data"]
    )
    scenario = next(f for f in fields if f["field_key"] == "scenario_type")
    deleted = org["admin"].delete(f"{API}/custom-fields/definitions/{scenario['id']}")
    assert deleted.status_code in (200, 204), deleted.text
    requirement = (
        org["admin"]
        .post(
            f"{API}/projects/{org['project_id']}/requirements",
            json={"title": "The system shall compute ACV on total loss"},
        )
        .json()["data"]
    )
    response = org["admin"].post(
        f"{API}/requirements/{requirement['id']}/generate-test-cases", json={"max_cases": 1}
    )
    drain_ai_jobs()
    run = detail(org["admin"], response.json()["data"]["id"])
    assert run["status"] == "completed_with_warnings"
    assert any("Scenario type" in w for w in run["result"]["warnings"])


# --- sweeps --------------------------------------------------------------------------------


def test_a_workflow_waiting_for_its_next_turn_is_not_expired_by_the_queue_limit(org) -> None:
    setting(org, "ai_workflow_turn_seconds", 0)
    setting(org, "ai_brd_batch_chars", 200)
    source = upload_brd(org["manager"], "simple_brd.md", project_id=org["project_id"])
    execution = start(org["manager"], source["id"], generate_test_cases=False)
    assert run_one_ai_job()

    db = SessionLocal()
    try:
        set_tenant_context(db, org["tenant_id"])
        row = db.execute(select(AIExecution).where(AIExecution.id == execution["id"])).scalar_one()
        long_ago = datetime.now(UTC) - timedelta(hours=2)
        row.created_at = long_ago
        row.status_changed_at = long_ago
        db.commit()
        executions.sweep_executions(db)
        set_tenant_context(db, org["tenant_id"])
        assert db.get(AIExecution, row.id).status == "queued"

        row = db.get(AIExecution, row.id)
        row.started_at = datetime.now(UTC) - timedelta(hours=10)
        db.commit()
        executions.sweep_executions(db)
        set_tenant_context(db, org["tenant_id"])
        swept = db.get(AIExecution, row.id)
        assert swept.status == "partially_completed"
        assert "time limit" in swept.error
    finally:
        db.close()
