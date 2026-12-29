"""Insurance rules (ADR-230): rules and versions, validation errors with paths,
maker-checker, the database freeze on submitted versions, effective dates and overlap,
evaluation (incomplete, not applicable, no approved version), retire, reject, citations,
permissions, tenant isolation, the agent tool and audit."""

from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import SessionLocal
from app.services.ai import tools
from tests.ai_helpers import add_user, bootstrap_tenant, client_for, login_and_verify
from tests.test_ai_knowledge import approved as approved_source
from tests.test_ai_knowledge import drain_jobs, upload

API = "/api/v1"

LICENCE = {"fact": "driver.has_valid_licence", "op": "eq", "value": True}
PA = {
    "any": [
        {"fact": "cover.pa_owner_driver", "op": "eq", "value": True},
        {"fact": "cover.other_pa_policy", "op": "eq", "value": True},
    ]
}
INDIVIDUAL = {"fact": "owner.type", "op": "eq", "value": "individual"}
CPA_OK = {
    "owner.type": "individual",
    "driver.has_valid_licence": True,
    "cover.pa_owner_driver": True,
}


def version_body(**overrides) -> dict:
    body = {
        "applicability": INDIVIDUAL,
        "requirement": {"all": [LICENCE, PA]},
        "outcome_on_fail": "refer",
        "message": "Owner-driver needs a valid licence and personal accident cover",
        "effective_from": "2026-01-01",
    }
    body.update(overrides)
    return body


@pytest.fixture
def org(client: TestClient, platform_admin: dict) -> dict:
    tenant_id = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    add_user(client, "manager@horizon.com", role="manager", name="Mia Manager")
    add_user(client, "lead@horizon.com", role="qa_lead", name="Lee Lead")
    add_user(client, "viewer@horizon.com", role="viewer", name="Vic Viewer")
    return {
        "tenant_id": tenant_id,
        "admin": client,
        "manager": client_for(client, tenant_id, "manager@horizon.com"),
        "lead": client_for(client, tenant_id, "lead@horizon.com"),
        "viewer": client_for(client, tenant_id, "viewer@horizon.com"),
    }


def create_rule(client: TestClient, key: str = "cpa.owner_driver", **extra) -> dict:
    response = client.post(
        f"{API}/ai/rules",
        json={
            "key": key,
            "name": "Compulsory PA for owner-driver",
            "category": "eligibility",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def draft(client: TestClient, rule_id: str, expect: int = 201, **overrides) -> dict:
    response = client.post(f"{API}/ai/rules/{rule_id}/versions", json=version_body(**overrides))
    assert response.status_code == expect, response.text
    return response.json()["data"] if expect == 201 else response.json()


def act(client: TestClient, rule_id: str, version_id: str, action: str, expect=200, **body):
    response = client.post(
        f"{API}/ai/rules/{rule_id}/versions/{version_id}/{action}", json=body or None
    )
    assert response.status_code == expect, response.text
    return response.json().get("data") if expect == 200 else response.json()


def live(org: dict, key: str = "cpa.owner_driver", **overrides) -> tuple[dict, dict]:
    """A rule whose version the manager wrote and the QA lead approved."""
    rule = create_rule(org["manager"], key)
    version = draft(org["manager"], rule["id"], **overrides)
    act(org["manager"], rule["id"], version["id"], "submit")
    return rule, act(org["lead"], rule["id"], version["id"], "approve")


def evaluate(client: TestClient, facts: dict, **extra) -> dict:
    response = client.post(f"{API}/ai/rules/evaluate", json={"facts": facts, **extra})
    assert response.status_code == 200, response.text
    return response.json()["data"]


# --- rules and drafts --------------------------------------------------------------------


def test_rule_keys_are_unique_and_only_managers_create(org) -> None:
    create_rule(org["manager"])
    duplicate = org["manager"].post(
        f"{API}/ai/rules", json={"key": "cpa.owner_driver", "name": "x", "category": "other"}
    )
    assert duplicate.status_code == 409
    forbidden = org["viewer"].post(
        f"{API}/ai/rules", json={"key": "a.b", "name": "x", "category": "other"}
    )
    assert forbidden.status_code == 403
    assert org["viewer"].get(f"{API}/ai/rules").status_code == 200
    bad = org["manager"].post(
        f"{API}/ai/rules", json={"key": "Bad Key", "name": "x", "category": "other"}
    )
    assert bad.status_code == 422


def test_an_invalid_condition_is_refused_with_its_path(org) -> None:
    rule = create_rule(org["manager"])
    body = draft(
        org["manager"],
        rule["id"],
        expect=422,
        requirement={"all": [LICENCE, {"fact": "vehicle.age_years", "op": "lt", "value": "old"}]},
    )
    assert body["error"]["fields"] == {"requirement": "$.all[1].value"}
    assert "number or a date" in body["error"]["message"]
    check = org["viewer"].post(
        f"{API}/ai/rules/check-condition", json={"condition": {"all": [LICENCE, PA]}}
    )
    assert check.json()["data"] == {
        "valid": True,
        "error": None,
        "path": None,
        "text": "(driver.has_valid_licence = yes AND (cover.pa_owner_driver = yes OR "
        "cover.other_pa_policy = yes))",
        "facts": ["driver.has_valid_licence", "cover.pa_owner_driver", "cover.other_pa_policy"],
    }
    invalid = org["viewer"].post(f"{API}/ai/rules/check-condition", json={"condition": {"all": []}})
    assert invalid.json()["data"]["valid"] is False
    assert invalid.json()["data"]["path"] == "$.all"


def test_one_open_version_at_a_time_and_drafts_can_change(org) -> None:
    rule = create_rule(org["manager"])
    v1 = draft(org["manager"], rule["id"])
    assert v1["version"] == 1 and v1["status"] == "draft"
    assert v1["applicability_text"] == 'owner.type = "individual"'
    draft(org["manager"], rule["id"], expect=409)
    edited = org["manager"].put(
        f"{API}/ai/rules/{rule['id']}/versions/{v1['id']}",
        json=version_body(outcome_on_fail="fail"),
    )
    assert edited.status_code == 200 and edited.json()["data"]["outcome_on_fail"] == "fail"
    assert (
        org["manager"].delete(f"{API}/ai/rules/{rule['id']}/versions/{v1['id']}").status_code == 204
    )
    assert draft(org["manager"], rule["id"])["version"] == 1  # a deleted draft leaves no gap


def test_a_draft_can_be_tried_against_sample_facts(org) -> None:
    rule = create_rule(org["manager"])
    v1 = draft(org["manager"], rule["id"])
    tried = act(org["viewer"], rule["id"], v1["id"], "test", facts={"owner.type": "individual"})
    assert tried["result"] == "incomplete"
    assert tried["missing_facts"] == [
        "driver.has_valid_licence",
        "cover.pa_owner_driver",
        "cover.other_pa_policy",
    ]
    assert act(org["viewer"], rule["id"], v1["id"], "test", facts=CPA_OK)["result"] == "pass"


# --- approval ----------------------------------------------------------------------------


def test_maker_checker_on_rule_versions(org) -> None:
    rule = create_rule(org["lead"])
    version = draft(org["lead"], rule["id"])
    act(org["lead"], rule["id"], version["id"], "approve", expect=409)  # not submitted
    submitted = act(org["lead"], rule["id"], version["id"], "submit")
    assert submitted["status"] == "pending_approval" and submitted["can_decide"] is False
    act(org["lead"], rule["id"], version["id"], "approve", expect=403)
    act(org["viewer"], rule["id"], version["id"], "approve", expect=403)
    detail = org["manager"].get(f"{API}/ai/rules/{rule['id']}").json()["data"]
    assert (
        detail["versions"][0]["can_decide"] is True and detail["open_status"] == "pending_approval"
    )
    done = act(org["manager"], rule["id"], version["id"], "approve", note="Matches the circular")
    assert done["status"] == "approved" and done["decided_by_name"] == "Mia Manager"
    after = org["viewer"].get(f"{API}/ai/rules").json()["data"][0]
    assert after["current_version"] == 1 and after["open_version"] is None

    own_rule = create_rule(org["admin"], "admin.rule")
    own = draft(org["admin"], own_rule["id"])
    act(org["admin"], own_rule["id"], own["id"], "submit")
    act(org["admin"], own_rule["id"], own["id"], "approve")  # an Admin is never stuck


def test_rejection_needs_a_reason(org) -> None:
    rule = create_rule(org["manager"])
    version = draft(org["manager"], rule["id"])
    act(org["manager"], rule["id"], version["id"], "submit")
    act(org["lead"], rule["id"], version["id"], "reject", expect=422)
    rejected = act(org["lead"], rule["id"], version["id"], "reject", note="Wrong circular")
    assert rejected["status"] == "rejected" and rejected["decision_note"] == "Wrong circular"
    assert draft(org["manager"], rule["id"])["version"] == 2  # the rule is open again


def test_a_submitted_version_is_frozen_in_the_database(org, db_session) -> None:
    rule, version = live(org)
    edit = org["manager"].put(
        f"{API}/ai/rules/{rule['id']}/versions/{version['id']}", json=version_body()
    )
    assert edit.status_code == 409
    db_session.execute(
        text(f"select set_config('app.current_tenant', '{org['tenant_id']}', false)")
    )
    with pytest.raises(DBAPIError, match="cannot be changed"):
        db_session.execute(
            text("UPDATE insurance_rule_versions SET message = 'tampered' WHERE id = :id"),
            {"id": version["id"]},
        )
    db_session.rollback()


def test_a_cited_document_must_be_approved_before_the_rule(org) -> None:
    source = upload(org["manager"])
    drain_jobs()
    rule = create_rule(org["manager"])
    version = draft(org["manager"], rule["id"], knowledge_source_id=source["id"], source_page=3)
    assert version["knowledge_source_title"] == "wording"
    act(org["manager"], rule["id"], version["id"], "submit")
    act(org["lead"], rule["id"], version["id"], "approve", expect=409)
    org["lead"].post(f"{API}/ai/knowledge/sources/{source['id']}/approve")
    act(org["lead"], rule["id"], version["id"], "approve")
    result = evaluate(org["viewer"], {"owner.type": "company"})["results"][0]
    assert result["citation"] == {
        "knowledge_source_id": source["id"],
        "title": "wording",
        "page": 3,
    }


# --- effective dates ---------------------------------------------------------------------


def test_a_later_version_ends_the_open_ended_one_the_day_before(org) -> None:
    rule, v1 = live(org)
    v2 = draft(org["manager"], rule["id"], effective_from="2026-07-01", outcome_on_fail="fail")
    act(org["manager"], rule["id"], v2["id"], "submit")
    act(org["lead"], rule["id"], v2["id"], "approve")
    versions = {
        v["version"]: v
        for v in org["viewer"].get(f"{API}/ai/rules/{rule['id']}").json()["data"]["versions"]
    }
    assert versions[1]["effective_to"] == "2026-06-30"
    assert versions[2]["effective_to"] is None

    failing = {"owner.type": "individual", "driver.has_valid_licence": False}
    june = evaluate(org["viewer"], failing, as_of="2026-06-30")["results"][0]
    july = evaluate(org["viewer"], failing, as_of="2026-07-01")["results"][0]
    assert (june["version"], june["result"]) == (1, "refer")
    assert (july["version"], july["result"]) == (2, "fail")
    before = evaluate(org["viewer"], failing, as_of="2025-12-31")["results"][0]
    assert before["result"] == "no_approved_version"


def test_an_overlap_that_cannot_be_resolved_is_refused(org) -> None:
    rule, _ = live(org, effective_from="2026-03-01")
    earlier = draft(org["manager"], rule["id"], effective_from="2026-01-01")
    act(org["manager"], rule["id"], earlier["id"], "submit")
    refused = act(org["lead"], rule["id"], earlier["id"], "approve", expect=409)
    assert "overlap version 1" in refused["error"]["message"]


def test_retired_versions_are_not_used(org) -> None:
    rule, version = live(org)
    assert evaluate(org["viewer"], CPA_OK)["results"][0]["result"] == "pass"
    act(org["lead"], rule["id"], version["id"], "retire")
    assert evaluate(org["viewer"], CPA_OK)["results"][0]["result"] == "no_approved_version"


# --- evaluation --------------------------------------------------------------------------


def test_evaluation_reports_every_outcome(org) -> None:
    live(org)
    live(
        org,
        "vehicle.age_limit",
        applicability=None,
        requirement={"fact": "vehicle.age_years", "op": "lte", "value": 15},
        outcome_on_fail="refer",
        message="Vehicles older than 15 years need underwriter referral",
    )
    create_rule(org["manager"], "unfinished.rule")

    result = evaluate(org["viewer"], {"owner.type": "individual", "vehicle.age_years": "16"})
    by_key = {r["rule_key"]: r for r in result["results"]}
    assert by_key["cpa.owner_driver"]["result"] == "incomplete"
    assert "driver.has_valid_licence" in by_key["cpa.owner_driver"]["message"]
    assert by_key["vehicle.age_limit"]["result"] == "refer"
    assert by_key["vehicle.age_limit"]["message"].startswith("Vehicles older")
    assert by_key["unfinished.rule"]["result"] == "no_approved_version"
    assert result["summary"] == {"incomplete": 1, "refer": 1, "no_approved_version": 1}
    trace = by_key["vehicle.age_limit"]["trace"]["requirement"][0]
    assert trace["actual"] == "16" and trace["result"] is False

    only = evaluate(org["viewer"], {"owner.type": "company"}, rule_keys=["cpa.owner_driver"])
    assert [r["result"] for r in only["results"]] == ["not_applicable"]
    unknown = org["viewer"].post(
        f"{API}/ai/rules/evaluate", json={"facts": {}, "rule_keys": ["nope"]}
    )
    assert unknown.status_code == 404


def test_the_rules_tool_records_rule_versions(org) -> None:
    live(org)
    db = SessionLocal()
    try:
        me = org["viewer"].get(f"{API}/auth/me").json()["data"]
        actor = SimpleNamespace(
            tenant_id=UUID(org["tenant_id"]),
            user_id=UUID(me["user_id"]),
            role_code="tester",
            permissions=set(me["permissions"]),
        )
        tool = tools.TOOLS["evaluate_rules"]
        assert tool.level == "L0" and tool.permissions == ("ai.rules.view",)
        result, detail = tool.run(SimpleNamespace(db=db, actor=actor), facts=CPA_OK)
        assert result.results[0].result == "pass"
        assert detail["rules"] == [{"key": "cpa.owner_driver", "version": 1, "result": "pass"}]
    finally:
        db.close()


def test_suggested_facts_are_listed(org) -> None:
    facts = org["viewer"].get(f"{API}/ai/rules/facts").json()["data"]
    assert {"name": "driver.has_valid_licence", "type": "bool"}.items() <= next(
        f for f in facts if f["name"] == "driver.has_valid_licence"
    ).items()


def test_another_tenants_rules_are_invisible(org, client, platform_admin) -> None:
    rule, _ = live(org)
    other = TestClient(client.app)
    tenant_b = bootstrap_tenant(other, platform_admin, name="Other Insurer")["tenant"]["id"]
    login_and_verify(other, tenant_b, "admin@horizon.com", "AdminPassw0rd!")
    assert other.get(f"{API}/ai/rules").json()["data"] == []
    assert other.get(f"{API}/ai/rules/{rule['id']}").status_code == 404
    assert evaluate(other, CPA_OK)["results"] == []


def test_rule_changes_are_audited(org, owner_engine) -> None:
    live(org)
    with owner_engine.connect() as conn:
        actions = (
            conn.execute(
                text(
                    "select action from audit_logs where action like 'ai.rule.%' order by created_at"
                )
            )
            .scalars()
            .all()
        )
    assert actions == [
        "ai.rule.created",
        "ai.rule.version_created",
        "ai.rule.version_submitted",
        "ai.rule.version_approved",
    ]


def test_source_helper_is_shared(org) -> None:
    """The knowledge helpers work for rule tests too (citation fixtures)."""
    assert approved_source(org)["status"] == "approved"
