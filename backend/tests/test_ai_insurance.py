"""Insurance validation (ADR-232): premium plans and their lifecycle, premium validation,
insurer quote comparison and policy document validation, against a scripted model."""

import copy
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import text

from app.core.config import get_settings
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
FIXTURES = Path(__file__).parent / "fixtures"
PLAN = json.loads((FIXTURES / "premium" / "private_car_plan.json").read_text())
FACTS = {
    "vehicle": {"idv": "500000", "zone": "A", "cubic_capacity": 1197, "age_years": 3},
    "previous_policy": {"claims_count": 0},
    "ncb": {"claim_free_years": 2},
    "cover": {"zero_dep": True, "pa_owner_driver": True},
}
# What the fixture plan gives for FACTS (worked by hand in test_premium_engine.py).
EXPECTED_LINES = [
    {"component": "od", "label": "Basic OD", "amount": "16415.00"},
    {"component": "ncb", "label": "No claim bonus", "amount": "4103.75"},
    {"component": "addon", "label": "Zero depreciation", "amount": "2000.00"},
    {"component": "tp", "label": "Third party", "amount": "3416.00"},
    {"component": "pa_cpa", "label": "CPA", "amount": "375.00"},
    {"component": "gst", "label": "GST", "amount": "3258.41"},
]
REFERENCE = {
    "insured.name": "Ramesh Kumar Sharma",
    "insured.phone": "+91 98765 43210",
    "vehicle.registration_number": "MH-12-AB-1234",
    "vehicle.engine_number": "K12MN7654321",
    "vehicle.chassis_number": "MA3EWDE1S00123456",
    "vehicle.manufacturing_year": "2022",
    "policy.number": "3001/MC/2026/000123",
    "policy.start_date": "01/04/2026",
    "policy.end_date": "2027-03-31",
    "policy.idv": "5,00,000",
    "premium.total": "21361",
    "premium.gst": 3258.41,
    "nominee.name": "Sunita Sharma",
    "nominee.age": 45,
    "appointee.name": "Raj Sharma",
    "cpa.sum_insured": "1500000",
}


# --- helpers -------------------------------------------------------------------------------


def drain_jobs() -> None:
    db = SessionLocal()
    try:
        while job_service.run_once(db, exclude_types=job_service.AI_JOB_TYPES):
            pass
    finally:
        db.close()


@pytest.fixture
def org(client: TestClient, platform_admin: dict, monkeypatch) -> dict:
    tenant_id = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    enable_ai(client)
    project = create_project(client)
    add_user(client, "manager@horizon.com", role="manager", name="Mia Manager")
    add_user(client, "lead@horizon.com", role="qa_lead", name="Lee Lead")
    fake = patch_provider(monkeypatch, FakeProvider())
    return {
        "tenant_id": tenant_id,
        "project_id": project["id"],
        "admin": client,
        "manager": client_for(client, tenant_id, "manager@horizon.com"),
        "lead": client_for(client, tenant_id, "lead@horizon.com"),
        "fake": fake,
        "monkeypatch": monkeypatch,
    }


def use(org: dict, provider: FakeProvider) -> FakeProvider:
    return patch_provider(org["monkeypatch"], provider)


def make_plan(
    org: dict,
    key: str = "acme_private_car",
    *,
    definition: dict | None = None,
    applicability: dict | None = None,
    effective_from: str = "2026-01-01",
    approve: bool = True,
) -> tuple[dict, dict]:
    manager, lead = org["manager"], org["lead"]
    created = manager.post(
        f"{API}/ai/premium-plans",
        json={"key": key, "name": f"{key} plan", "insurer": "Acme", "product": "Private car"},
    )
    assert created.status_code in (201, 409), created.text
    plans = manager.get(f"{API}/ai/premium-plans").json()["data"]
    plan = next(p for p in plans if p["key"] == key)
    body = {"definition": definition or PLAN, "effective_from": effective_from}
    if applicability:
        body["applicability"] = applicability
    version = manager.post(f"{API}/ai/premium-plans/{plan['id']}/versions", json=body)
    assert version.status_code == 201, version.text
    vid = version.json()["data"]["id"]
    if approve:
        submitted = manager.post(f"{API}/ai/premium-plans/{plan['id']}/versions/{vid}/submit")
        assert submitted.status_code == 200, submitted.text
        approved = lead.post(f"{API}/ai/premium-plans/{plan['id']}/versions/{vid}/approve", json={})
        assert approved.status_code == 200, approved.text
    return plan, version.json()["data"]


def run(client: TestClient, path: str, body: dict, expect: int = 202) -> dict:
    response = client.post(f"{API}{path}", json=body)
    assert response.status_code == expect, response.text
    if expect != 202:
        return response.json()
    drain_ai_jobs()
    detail = client.get(f"{API}/ai/executions/{response.json()['data']['id']}")
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["status"] != "failed", (data.get("error"), data.get("steps"))
    return data


def upload(client: TestClient, name: str, doc_type: str, contents: bytes | None = None) -> dict:
    raw = contents if contents is not None else (FIXTURES / "insurance" / name).read_bytes()
    response = client.post(
        f"{API}/ai/knowledge/sources",
        files={"file": (name, raw)},
        data={"doc_type": doc_type, "title": name.rsplit(".", 1)[0]},
    )
    assert response.status_code == 201, response.text
    drain_jobs()
    return response.json()["data"]


def row(result: dict, field: str, title: str | None = None) -> dict:
    return next(
        r
        for r in result["fields"]
        if r["field"] == field and (title is None or r["document"] == title)
    )


# --- premium plans -------------------------------------------------------------------------


def test_plan_lifecycle_maker_checker_and_try(org) -> None:
    manager, lead = org["manager"], org["lead"]
    plan, version = make_plan(org, approve=False)
    assert version["status"] == "draft"
    assert version["summary"]["components"][-1] == "total"
    od = next(s for s in version["steps"] if s["key"] == "od_basic")
    assert od["formula"] == "(vehicle.idv × od_rate_used %)"

    tried = manager.post(
        f"{API}/ai/premium-plans/{plan['id']}/versions/{version['id']}/try",
        json={"inputs": FACTS},
    )
    assert tried.status_code == 200, tried.text
    assert tried.json()["data"]["total"] == "21361"

    vid = version["id"]
    assert (
        manager.post(f"{API}/ai/premium-plans/{plan['id']}/versions/{vid}/submit").status_code
        == 200
    )
    # The author cannot approve; the manager lacks the permission anyway, the lead can.
    own = lead.post(
        f"{API}/ai/premium-plans",
        json={"key": "lead_plan", "name": "Lead plan"},
    ).json()["data"]
    lead_version = lead.post(
        f"{API}/ai/premium-plans/{own['id']}/versions",
        json={"definition": PLAN, "effective_from": "2026-01-01"},
    )
    if lead_version.status_code == 201:
        lv = lead_version.json()["data"]["id"]
        lead.post(f"{API}/ai/premium-plans/{own['id']}/versions/{lv}/submit")
        refused = lead.post(f"{API}/ai/premium-plans/{own['id']}/versions/{lv}/approve", json={})
        assert refused.status_code == 403
        assert "you wrote" in refused.json()["error"]["message"]
    approved = lead.post(f"{API}/ai/premium-plans/{plan['id']}/versions/{vid}/approve", json={})
    assert approved.status_code == 200, approved.text
    detail = manager.get(f"{API}/ai/premium-plans/{plan['id']}").json()["data"]
    assert detail["current_version"] == 1

    # Frozen once submitted: the database refuses a change to what it says.
    db = SessionLocal()
    try:
        set_tenant_context(db, org["tenant_id"])
        with pytest.raises(Exception, match="cannot be changed"):
            db.execute(
                text("UPDATE premium_plan_versions SET definition = '{}'::jsonb WHERE id = :id"),
                {"id": vid},
            )
        db.rollback()
    finally:
        db.close()


def test_invalid_definition_is_refused_with_its_path(org) -> None:
    manager = org["manager"]
    plan = manager.post(f"{API}/ai/premium-plans", json={"key": "bad", "name": "Bad plan"}).json()[
        "data"
    ]
    broken = copy.deepcopy(PLAN)
    broken["steps"][1]["expr"] = {"step": "gst"}
    response = manager.post(
        f"{API}/ai/premium-plans/{plan['id']}/versions",
        json={"definition": broken, "effective_from": "2026-01-01"},
    )
    assert response.status_code == 422
    assert "$.steps[1].expr.step" in response.text
    check = manager.post(f"{API}/ai/premium-plans/check-definition", json={"definition": broken})
    assert check.json()["data"]["valid"] is False
    assert check.json()["data"]["path"] == "$.steps[1].expr.step"
    ok = manager.post(f"{API}/ai/premium-plans/check-definition", json={"definition": PLAN})
    assert ok.json()["data"]["valid"] is True


def test_a_later_version_ends_the_open_ended_one(org) -> None:
    plan, _ = make_plan(org)
    changed = copy.deepcopy(PLAN)
    changed["tables"][1]["rows"][1]["value"] = "3500"
    _, second = make_plan(org, definition=changed, effective_from="2026-07-01")
    detail = org["manager"].get(f"{API}/ai/premium-plans/{plan['id']}").json()["data"]
    first = next(v for v in detail["versions"] if v["version"] == 1)
    assert first["effective_to"] == "2026-06-30"
    assert second["version"] == 2


# --- premium validation --------------------------------------------------------------------


def test_reconciliation_across_the_lifecycle(org) -> None:
    make_plan(org)
    policy_lines = [dict(line) for line in EXPECTED_LINES]
    policy_lines[-1]["amount"] = "3258.40"  # one paisa off: a rounding difference
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {
            "facts": FACTS,
            "as_of": "2026-05-01",
            "stages": [
                {"stage": "ledger", "total": "21461"},
                {"stage": "quotation", "lines": EXPECTED_LINES, "total": "21361"},
                {"stage": "policy", "lines": policy_lines, "total": "21361"},
            ],
        },
    )
    assert result["status"] in ("completed", "completed_with_warnings"), result
    out = result["result"]
    assert out["plan"]["key"] == "acme_private_car" and out["plan"]["version"] == 1
    assert out["calculation"]["total"] == "21361"
    assert [s["stage"] for s in out["stages"]] == ["quotation", "policy", "ledger"]
    quotation = {r["component"]: r for r in out["stages"][0]["comparison"]}
    assert all(r["status"] == "match" for r in quotation.values()), quotation
    policy = {r["component"]: r for r in out["stages"][1]["comparison"]}
    assert policy["gst"]["status"] == "rounding_difference"
    assert policy["gst"]["difference"] == "-0.01"
    ledger = out["stages"][2]["comparison"]
    assert [r["component"] for r in ledger] == ["total"]  # a total-only stage
    assert ledger[0]["status"] == "mismatch" and ledger[0]["difference"] == "100"
    first_step = {r["component"]: r for r in out["lifecycle"][0]["rows"]}
    assert first_step["gst"]["status"] == "rounding_difference"
    assert out["lifecycle"][1]["rows"][0]["status"] == "changed"
    assert out["conclusion"] == "discrepancies_found"
    assert any("Financial ledger" in f and "Total premium" in f for f in out["follow_ups"])
    assert out["explanation"] == "The figures differ; check the GST rounding first."
    prompt = org["fake"].calls_for("explain_premium")[0]["prompt"]
    assert "21461" in prompt and "mismatch" in prompt
    # Matching components are named, not priced: fewer numbers for the model to misuse.
    assert "Matching: Own damage (OD)" in prompt and "16415.00" not in prompt


def test_an_explanation_with_an_invented_amount_is_dropped(org) -> None:
    make_plan(org)
    use(
        org, FakeProvider(scripted={"explain_premium": [{"explanation": "GST is short by 77.70."}]})
    )
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {"facts": FACTS, "stages": [{"stage": "ledger", "total": "21000"}]},
    )
    assert result["status"] == "completed_with_warnings"
    assert result["result"]["explanation"] is None
    assert any("not in the calculation" in w for w in result["result"]["warnings"])


def test_no_explanation_needed_when_everything_reconciles(org) -> None:
    make_plan(org)
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {
            "facts": FACTS,
            "stages": [{"stage": "policy", "lines": EXPECTED_LINES, "total": "21361"}],
        },
    )
    assert result["result"]["conclusion"] == "reconciled"
    assert result["result"]["explanation"] is None
    assert org["fake"].calls_for("explain_premium") == []


def test_lines_without_a_stated_total_compare_their_sum(org) -> None:
    make_plan(org)
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {
            "facts": FACTS,
            "stages": [{"stage": "policy", "lines": EXPECTED_LINES}],
            "explain": False,
        },
    )
    assert result["result"]["conclusion"] == "reconciled"
    total = result["result"]["stages"][0]["comparison"][-1]
    assert total["label"] == "Total premium (sum of the lines)"
    # 16415 + 3416 + 375 + 2000 − 4103.75 + 3258.41; the plan rounds the total to 21361.
    assert (total["actual"], total["status"]) == ("21360.66", "rounding_difference")


def test_missing_input_gives_incomplete_and_no_expected_total(org) -> None:
    make_plan(org)
    facts = copy.deepcopy(FACTS)
    del facts["vehicle"]["zone"]
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {
            "facts": facts,
            "explain": False,
            "stages": [{"stage": "policy", "lines": EXPECTED_LINES, "total": "21361"}],
        },
    )
    out = result["result"]
    assert out["conclusion"] == "incomplete"
    assert out["calculation"]["total"] is None
    assert "vehicle.zone" in out["calculation"]["missing_inputs"]
    rows = {r["component"]: r for r in out["stages"][0]["comparison"]}
    assert rows["od"]["status"] == "incomplete" and rows["total"]["expected"] is None
    assert rows["tp"]["status"] == "match"
    assert any("vehicle.zone" in f for f in out["follow_ups"])


def test_component_checks_duplicates_unexpected_and_wrong_total(org) -> None:
    make_plan(org)
    facts = copy.deepcopy(FACTS)
    facts["cover"]["zero_dep"] = False
    lines = [*EXPECTED_LINES, {"component": "tp", "label": "Third party", "amount": "0"}]
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {
            "facts": facts,
            "explain": False,
            "stages": [{"stage": "proposal", "lines": lines, "total": "30000"}],
        },
    )
    stage = result["result"]["stages"][0]
    kinds = {i["kind"] for i in stage["issues"]}
    assert kinds == {"duplicate_line", "total_mismatch"}
    rows = {r["component"]: r for r in stage["comparison"]}
    assert rows["addon"]["status"] == "unexpected"  # zero dep not chosen, yet charged


def test_no_approved_plan_is_refused_at_once(org) -> None:
    refused = run(org["manager"], "/ai/insurance/premium-validation", {"facts": FACTS}, expect=409)
    assert "No approved premium plan" in refused["error"]["message"]
    make_plan(org, approve=False)
    refused = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {"facts": FACTS, "plan_key": "acme_private_car"},
        expect=409,
    )
    assert "no approved version in force" in refused["error"]["message"]


def test_plan_chosen_by_applicability(org) -> None:
    make_plan(org, "car", applicability={"fact": "policy.product", "op": "eq", "value": "car"})
    make_plan(org, "bike", applicability={"fact": "policy.product", "op": "eq", "value": "bike"})
    facts = {**FACTS, "policy": {"product": "car"}}
    result = run(
        org["manager"], "/ai/insurance/premium-validation", {"facts": facts, "explain": False}
    )
    assert result["result"]["plan"]["key"] == "car"
    refused = run(org["manager"], "/ai/insurance/premium-validation", {"facts": FACTS}, expect=409)
    assert "More than one premium plan may apply" in refused["error"]["message"]


def test_a_stage_read_from_a_document(org) -> None:
    make_plan(org)
    source = upload(org["manager"], "policy_schedule.txt", "policy_schedule")
    result = run(
        org["manager"],
        "/ai/insurance/premium-validation",
        {
            "facts": FACTS,
            "explain": False,
            "stages": [{"stage": "policy", "source_id": source["id"]}],
        },
    )
    stage = result["result"]["stages"][0]
    rows = {r["component"]: r for r in stage["comparison"]}
    assert all(r["status"] == "match" for r in rows.values()), rows
    assert stage["document"]["pages"]["od"] == 2
    assert result["result"]["conclusion"] == "reconciled"


def test_insurer_quotes_compared(org) -> None:
    make_plan(org)
    beta = [dict(line) for line in EXPECTED_LINES]
    beta[0]["amount"] = "15000.00"
    result = run(
        org["manager"],
        "/ai/insurance/quote-comparison",
        {
            "facts": FACTS,
            "explain": False,
            "quotes": [
                {
                    "insurer": "Acme",
                    "plan_key": "acme_private_car",
                    "lines": EXPECTED_LINES,
                    "total": "21361",
                },
                {"insurer": "Beta", "lines": beta, "total": "25000"},
            ],
        },
    )
    out = result["result"]
    od = next(r for r in out["matrix"] if r["component"] == "od")
    assert od["lowest"] == ["Beta"] and od["spread"] == "1415.00"
    total = next(r for r in out["matrix"] if r["component"] == "total")
    assert total["lowest"] == ["Acme"]
    beta_out = next(q for q in out["quotes"] if q["insurer"] == "Beta")
    assert beta_out["issues"][0]["kind"] == "total_mismatch"
    acme = next(q for q in out["quotes"] if q["insurer"] == "Acme")
    assert all(r["status"] == "match" for r in acme["comparison"])


# --- policy document validation ------------------------------------------------------------


def test_documents_checked_field_by_field(org) -> None:
    manager = org["manager"]
    schedule = upload(manager, "policy_schedule.txt", "policy_schedule")
    invoice = upload(manager, "invoice.txt", "invoice")
    result = run(
        manager,
        "/ai/insurance/document-validation",
        {
            "documents": [{"source_id": schedule["id"]}, {"source_id": invoice["id"]}],
            "reference": REFERENCE,
            "use_model": False,
        },
    )
    assert result["status"] in ("completed", "completed_with_warnings"), result
    out = result["result"]
    s, i = "policy_schedule", "invoice"
    assert row(out, "insured.name", s)["result"] == "match"  # MR., capitals
    assert row(out, "vehicle.registration_number", s)["result"] == "match"
    assert row(out, "policy.start_date", s)["result"] == "match"
    assert row(out, "policy.idv", s)["result"] == "match"
    assert row(out, "premium.gst", s)["result"] == "match"
    year = row(out, "vehicle.manufacturing_year", s)
    assert year["result"] == "mismatch" and year["found"] == "2023" and year["page"] == 1
    assert year["confidence"].startswith("High")
    assert row(out, "cpa.sum_insured", s)["result"] == "missing_in_document"
    assert row(out, "insured.email", s)["result"] == "missing_in_source"
    assert row(out, "appointee.name", s)["result"] == "not_applicable"  # nominee is 45
    assert row(out, "insured.name", i)["result"] == "requires_manual_review"  # Ramesh K
    assert row(out, "policy.number", i)["result"] == "mismatch"
    assert not any(r["document"] == i and r["field"] == "nominee.name" for r in out["fields"])
    numbers = next(x for x in out["inconsistencies"] if x["field"] == "policy.number")
    assert {v["value"] for v in numbers["values"]} == {
        "3001/MC/2026/000123",
        "3001/MC/2026/000124",
    }
    assert out["overall"] == "failed"
    assert out["summary"]["match"] >= 8
    # The injection line in the schedule changed nothing, and no model was asked.
    assert org["fake"].calls == []


def test_scanned_pages_are_unable_to_extract_not_missing(org) -> None:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.drawString(40, 800, "Policy Number: 3001/MC/2026/000123")
    pdf.drawString(40, 784, "Insured Name: Ramesh Kumar Sharma")
    pdf.showPage()
    pdf.rect(40, 400, 300, 300, fill=1)  # an image-like page with no text layer
    pdf.showPage()
    pdf.save()
    source = upload(org["manager"], "scanned.pdf", "policy_schedule", buffer.getvalue())
    result = run(
        org["manager"],
        "/ai/insurance/document-validation",
        {"documents": [{"source_id": source["id"]}], "reference": REFERENCE, "use_model": True},
    )
    out = result["result"]
    assert out["documents"][0]["unreadable_pages"] == [2]
    assert row(out, "policy.number")["result"] == "match"
    nominee = row(out, "nominee.name")
    assert nominee["result"] == "unable_to_extract"
    assert "no readable text" in nominee["confidence"]
    assert not any(r["result"] == "missing_in_document" for r in out["fields"])
    assert org["fake"].calls_for("find_document_fields") == []  # never on unreadable docs


def test_model_search_is_used_only_with_a_verified_quote(org) -> None:
    fake = use(
        org,
        FakeProvider(
            scripted={
                "find_document_fields": [
                    {
                        "items": [
                            {
                                "field": "cpa.sum_insured",
                                "value": "20,00,000",
                                "page": 2,
                                "quote": "CPA sum insured is Rs. 20,00,000",  # not on the page
                            },
                            {
                                "field": "cpa.sum_insured",
                                "value": "15,00,000",
                                "page": 2,
                                "quote": "personal accident cover of Rs. 15,00,000",
                            },
                            {
                                "field": "insured.name",  # not asked for: found by label
                                "value": "Someone Else",
                                "page": 1,
                                "quote": "Someone Else",
                            },
                        ]
                    }
                ]
            }
        ),
    )
    schedule = upload(org["manager"], "policy_schedule.txt", "policy_schedule")
    result = run(
        org["manager"],
        "/ai/insurance/document-validation",
        {"documents": [{"source_id": schedule["id"]}], "reference": REFERENCE},
    )
    out = result["result"]
    cpa = row(out, "cpa.sum_insured")
    assert cpa["result"] == "match" and cpa["method"] == "model"
    assert cpa["confidence"].startswith("Medium")
    assert row(out, "insured.name")["result"] == "match"
    assert any("ignored" in w for w in result["result"]["warnings"])
    prompt = fake.calls_for("find_document_fields")[0]["prompt"]
    assert "cpa.sum_insured" in prompt and "insured.name" not in prompt.split("<document>")[0]


def test_a_model_value_that_differs_is_manual_review_not_mismatch(org) -> None:
    use(
        org,
        FakeProvider(
            scripted={
                "find_document_fields": [
                    {
                        "items": [
                            {
                                "field": "cpa.sum_insured",
                                "value": "15,00,000",
                                "page": 2,
                                "quote": "personal accident cover of Rs. 15,00,000",
                            }
                        ]
                    }
                ]
            }
        ),
    )
    schedule = upload(org["manager"], "policy_schedule.txt", "policy_schedule")
    reference = {**REFERENCE, "cpa.sum_insured": "1000000"}
    result = run(
        org["manager"],
        "/ai/insurance/document-validation",
        {"documents": [{"source_id": schedule["id"]}], "reference": reference},
    )
    cpa = row(result["result"], "cpa.sum_insured")
    assert cpa["result"] == "requires_manual_review"
    assert "check the page by hand" in cpa["note"]


def test_model_calls_are_capped(org) -> None:
    org["monkeypatch"].setattr(get_settings(), "ai_document_model_calls", 0)
    schedule = upload(org["manager"], "policy_schedule.txt", "policy_schedule")
    result = run(
        org["manager"],
        "/ai/insurance/document-validation",
        {"documents": [{"source_id": schedule["id"]}], "reference": REFERENCE},
    )
    assert org["fake"].calls_for("find_document_fields") == []
    assert row(result["result"], "cpa.sum_insured")["result"] == "missing_in_document"


def test_documents_to_validate_are_never_approved_or_searched(org) -> None:
    schedule = upload(org["manager"], "policy_schedule.txt", "policy_schedule")
    refused = org["lead"].post(f"{API}/ai/knowledge/sources/{schedule['id']}/approve")
    assert refused.status_code == 409
    assert "evidence, not knowledge" in refused.json()["error"]["message"]
    # Even if one were marked approved, search leaves it out.
    db = SessionLocal()
    try:
        set_tenant_context(db, org["tenant_id"])
        db.execute(
            text("UPDATE ai_knowledge_sources SET status = 'approved' WHERE id = :id"),
            {"id": schedule["id"]},
        )
        db.commit()
    finally:
        db.close()
    hits = org["manager"].get(f"{API}/ai/knowledge/search", params={"q": "Ramesh Sharma nominee"})
    assert hits.status_code == 200, hits.text
    assert hits.json()["data"] == []


def test_a_document_the_user_cannot_see_is_refused_at_once(org) -> None:
    response = org["manager"].post(
        f"{API}/ai/insurance/document-validation",
        json={"documents": [{"source_id": "00000000-0000-0000-0000-000000000001"}]},
    )
    assert response.status_code == 404


def test_field_catalogue_is_listed(org) -> None:
    fields = org["manager"].get(f"{API}/ai/insurance/document-fields").json()["data"]
    keys = {f["key"] for f in fields}
    assert {"insured.name", "vehicle.chassis_number", "premium.gst", "cpa.cover"} <= keys
