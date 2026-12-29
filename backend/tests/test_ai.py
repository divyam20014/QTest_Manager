"""The five AI features, end to end, on the agent platform (ADR-045/046/047/060, ADR-229).

Each request is accepted with 202 and an execution; the test then runs the queued
job inline (as the worker's AI lane does) and reads the finished execution. The
result has the same shape the synchronous endpoints returned before ADR-229.

Invariants kept from before: AI is additive and off by default; generated test cases
are always `draft`; review, change analysis and root cause never change a record;
every model call is metered, failures included; tenants and projects stay isolated.
"""

from fastapi.testclient import TestClient

from tests.ai_helpers import (
    CASE_FIELDS,
    FakeProvider,
    add_user,
    bootstrap_tenant,
    client_for,
    create_defect,
    create_project,
    create_test_case,
    enable_ai,
    login_and_verify,
    patch_provider,
    run_ai,
    setup_admin_project_and_requirement,
    tenant_data,
)

# --- AI Test Case Generator --------------------------------------------------------------------


def test_generation_is_rejected_when_ai_is_not_enabled(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    patch_provider(monkeypatch, FakeProvider())

    response = client.post(f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={})
    assert response.status_code == 409, response.text


def test_generation_creates_draft_test_cases_linked_to_the_requirement(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())

    execution = run_ai(
        client,
        client.post(
            f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={"max_cases": 2}
        ),
    )
    assert execution["status"] == "completed", execution
    assert execution["agent_key"] == "test_architect"
    data = execution["result"]
    assert len(data["items"]) == 2
    assert data["total_tokens"] == 100
    # Draft-not-published invariant: AI never produces anything but a draft.
    assert all(item["status"] == "draft" for item in data["items"])
    calls = provider.calls_for("generate_test_cases")
    assert len(calls) == 1
    assert "System shall calculate ACV on total loss" in calls[0]["prompt"]
    assert "at most 2 distinct test cases" in calls[0]["prompt"]

    detail = client.get(f"/api/v1/requirements/{requirement_id}").json()["data"]
    assert detail["linked_test_case_count"] == 2
    coverage = client.get(f"/api/v1/projects/{project_id}/requirements/coverage").json()["data"]
    assert coverage["covered_requirements"] == 1


def test_generation_skips_unusable_suggestions_with_a_warning(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    cases = [
        {
            "title": "Bad",
            "description": "too short a title",
            **CASE_FIELDS,
            "steps": [{"action": "a", "expected": "b"}],
        },
        {
            "title": "Verify a usable test case",
            "description": "ok",
            **CASE_FIELDS,
            "steps": [{"action": "a", "expected": "b"}],
        },
    ]
    patch_provider(monkeypatch, FakeProvider(cases=cases))

    execution = run_ai(
        client, client.post(f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={})
    )
    assert execution["status"] == "completed_with_warnings"
    assert len(execution["result"]["items"]) == 1
    assert execution["result"]["warnings"]


def test_generation_records_usage_including_on_provider_failure(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())

    run_ai(
        client,
        client.post(
            f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={"max_cases": 1}
        ),
    )
    usage = client.get("/api/v1/ai/usage").json()["data"]
    assert usage["total_requests"] == 1
    assert usage["successful_requests"] == 1
    assert usage["total_tokens"] == 100

    provider = patch_provider(monkeypatch, FakeProvider(raises=True))
    failed = run_ai(
        client,
        client.post(
            f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={"max_cases": 1}
        ),
    )
    assert failed["status"] == "failed"
    assert "simulated provider failure" in failed["error"]
    assert len(provider.calls) == 2  # one retry

    usage_after = client.get("/api/v1/ai/usage").json()["data"]
    assert usage_after["total_requests"] == 2  # one request, whatever the attempts
    assert usage_after["successful_requests"] == 1


def test_tester_without_project_membership_cannot_generate(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    tenant_id, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())
    add_user(client, "tester@horizon.com")
    tester_client = client_for(client, tenant_id, "tester@horizon.com")

    response = tester_client.post(
        f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={}
    )
    assert response.status_code == 403, response.text


def test_ai_disabled_core_test_case_creation_is_unaffected(
    client: TestClient, platform_admin: dict
) -> None:
    """AI stays additive (ADR-045): with AI untouched (disabled, default), manual test
    case creation on the same project works exactly as before."""
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={
            "title": "Manually authored case",
            "priority": "High",
            "steps": [{"action": "Do X", "expected": "Y happens"}],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "draft"


def test_ai_usage_is_tenant_isolated(client: TestClient, platform_admin: dict, monkeypatch) -> None:
    _, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())
    run_ai(
        client,
        client.post(
            f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={"max_cases": 1}
        ),
    )

    other_client = TestClient(client.app)
    other_bootstrap = bootstrap_tenant(other_client, platform_admin, name="Summit Casualty")
    login_and_verify(
        other_client, other_bootstrap["tenant"]["id"], "admin@horizon.com", "AdminPassw0rd!"
    )
    assert other_client.get("/api/v1/ai/usage").json()["data"]["total_requests"] == 0


# --- AI Test Case Reviewer -------------------------------------------------------------------


def test_review_is_rejected_when_ai_is_not_enabled(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    patch_provider(monkeypatch, FakeProvider())

    response = client.post(f"/api/v1/test-cases/{case['id']}/ai-review")
    assert response.status_code == 409, response.text


def test_review_returns_suggestions_and_does_not_mutate_the_test_case(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())
    before = client.get(f"/api/v1/test-cases/{case['id']}").json()["data"]

    execution = run_ai(client, client.post(f"/api/v1/test-cases/{case['id']}/ai-review"))
    assert execution["status"] == "completed"
    data = execution["result"]
    assert len(data["suggestions"]) == 2
    assert data["suggestions"][0]["category"] == "clarity"
    assert data["total_tokens"] == 20
    calls = provider.calls_for("review_test_case")
    assert len(calls) == 1
    assert "Verify ACV Calculation" in calls[0]["prompt"]

    # No-auto-mutation invariant: the test case itself is untouched.
    after = client.get(f"/api/v1/test-cases/{case['id']}").json()["data"]
    assert after == before


def test_review_records_usage_including_on_provider_failure(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())

    run_ai(client, client.post(f"/api/v1/test-cases/{case['id']}/ai-review"))
    usage = client.get("/api/v1/ai/usage").json()["data"]
    assert usage["total_requests"] == 1
    assert usage["successful_requests"] == 1
    assert usage["total_tokens"] == 20

    patch_provider(monkeypatch, FakeProvider(raises=True))
    failed = run_ai(client, client.post(f"/api/v1/test-cases/{case['id']}/ai-review"))
    assert failed["status"] == "failed"

    usage_after = client.get("/api/v1/ai/usage").json()["data"]
    assert usage_after["total_requests"] == 2
    assert usage_after["successful_requests"] == 1


def test_review_with_no_issues_returns_empty_suggestions(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider(suggestions=[]))

    execution = run_ai(client, client.post(f"/api/v1/test-cases/{case['id']}/ai-review"))
    assert execution["result"]["suggestions"] == []


def test_tester_without_project_membership_cannot_review(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    tenant_id, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())
    add_user(client, "tester@horizon.com")
    tester_client = client_for(client, tenant_id, "tester@horizon.com")

    response = tester_client.post(f"/api/v1/test-cases/{case['id']}/ai-review")
    assert response.status_code == 403, response.text


def test_tester_with_project_membership_can_review_view_level_access(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    """Review reuses view-level access (same as GET /test-cases/{id})."""
    tenant_id, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())
    tester_id = add_user(client, "tester@horizon.com")
    client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": tester_id})
    tester_client = client_for(client, tenant_id, "tester@horizon.com")

    execution = run_ai(
        tester_client, tester_client.post(f"/api/v1/test-cases/{case['id']}/ai-review")
    )
    assert execution["status"] == "completed"


# --- Requirement Change Analyzer -------------------------------------------------------------


def _requirement_with_links(
    client: TestClient, project_id: str, requirement_id: str, titles: list[str]
) -> list[dict]:
    cases = [create_test_case(client, project_id, t) for t in titles]
    for case in cases:
        client.post(
            f"/api/v1/requirements/{requirement_id}/test-cases", json={"test_case_id": case["id"]}
        )
    return cases


def test_analyze_change_is_rejected_when_ai_is_not_enabled(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    _requirement_with_links(client, project_id, requirement_id, ["Verify ACV Calculation"])
    client.patch(f"/api/v1/requirements/{requirement_id}", json={"description": "v2 text"})
    patch_provider(monkeypatch, FakeProvider())

    response = client.post(f"/api/v1/requirements/{requirement_id}/analyze-change")
    assert response.status_code == 409, response.text


def test_analyze_change_requires_a_prior_version(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    """A requirement still on version 1 has nothing to compare against: refused at once,
    nothing queued."""
    _, project_id, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    _requirement_with_links(client, project_id, requirement_id, ["Verify ACV Calculation"])
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())

    response = client.post(f"/api/v1/requirements/{requirement_id}/analyze-change")
    assert response.status_code == 409, response.text
    assert client.get("/api/v1/ai/executions").json()["data"]["total"] == 0


def test_analyze_change_returns_findings_and_does_not_mutate_anything(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    case_a, case_b = _requirement_with_links(
        client, project_id, requirement_id, ["Verify ACV Calculation", "Verify Unrelated Flow"]
    )
    client.patch(f"/api/v1/requirements/{requirement_id}", json={"description": "v2 text"})
    enable_ai(client)
    findings = [
        {"index": 1, "needs_review": True, "reason": "ACV formula touched"},
        {"index": 2, "needs_review": False, "reason": "Unrelated"},
    ]
    provider = patch_provider(monkeypatch, FakeProvider(findings=findings))
    before_req = client.get(f"/api/v1/requirements/{requirement_id}").json()["data"]
    before_a = client.get(f"/api/v1/test-cases/{case_a['id']}").json()["data"]

    execution = run_ai(client, client.post(f"/api/v1/requirements/{requirement_id}/analyze-change"))
    data = execution["result"]
    assert data["old_version_number"] == 1
    assert data["new_version_number"] == 2
    by_id = {f["test_case_id"]: f for f in data["findings"]}
    assert by_id[case_a["id"]]["needs_review"] is True
    assert by_id[case_b["id"]]["needs_review"] is False
    calls = provider.calls_for("analyze_requirement_change")
    assert len(calls) == 1
    assert "v2 text" in calls[0]["prompt"]

    # No-auto-mutation invariant.
    assert client.get(f"/api/v1/requirements/{requirement_id}").json()["data"] == before_req
    assert client.get(f"/api/v1/test-cases/{case_a['id']}").json()["data"] == before_a


def test_analyze_change_with_a_missing_assessment_warns(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    _requirement_with_links(client, project_id, requirement_id, ["Verify A case", "Verify B case"])
    client.patch(f"/api/v1/requirements/{requirement_id}", json={"description": "v2 text"})
    enable_ai(client)
    findings = [{"index": 1, "needs_review": True, "reason": "Touched"}]
    patch_provider(monkeypatch, FakeProvider(findings=findings))

    execution = run_ai(client, client.post(f"/api/v1/requirements/{requirement_id}/analyze-change"))
    assert execution["status"] == "completed_with_warnings"
    assert execution["result"]["findings"][1]["reason"] == "No assessment returned."


def test_analyze_change_with_no_linked_test_cases_returns_empty_without_calling_provider(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    client.patch(f"/api/v1/requirements/{requirement_id}", json={"description": "v2 text"})
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())

    execution = run_ai(client, client.post(f"/api/v1/requirements/{requirement_id}/analyze-change"))
    assert execution["status"] == "completed"
    assert execution["result"]["findings"] == []
    assert provider.calls == []
    assert client.get("/api/v1/ai/usage").json()["data"]["total_requests"] == 0


def test_analyze_change_records_usage_including_on_provider_failure(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    _requirement_with_links(client, project_id, requirement_id, ["Verify ACV Calculation"])
    client.patch(f"/api/v1/requirements/{requirement_id}", json={"description": "v2 text"})
    enable_ai(client)
    patch_provider(
        monkeypatch, FakeProvider(findings=[{"index": 1, "needs_review": False, "reason": "x"}])
    )

    run_ai(client, client.post(f"/api/v1/requirements/{requirement_id}/analyze-change"))
    usage = client.get("/api/v1/ai/usage").json()["data"]
    assert usage["total_requests"] == 1
    assert usage["successful_requests"] == 1

    patch_provider(monkeypatch, FakeProvider(raises=True))
    failed = run_ai(client, client.post(f"/api/v1/requirements/{requirement_id}/analyze-change"))
    assert failed["status"] == "failed"
    usage_after = client.get("/api/v1/ai/usage").json()["data"]
    assert usage_after["total_requests"] == 2
    assert usage_after["successful_requests"] == 1


def test_tester_without_project_membership_cannot_analyze_change(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    tenant_id, project_id, requirement_id = setup_admin_project_and_requirement(
        client, platform_admin
    )
    _requirement_with_links(client, project_id, requirement_id, ["Verify ACV Calculation"])
    client.patch(f"/api/v1/requirements/{requirement_id}", json={"description": "v2 text"})
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())
    add_user(client, "tester@horizon.com")
    tester_client = client_for(client, tenant_id, "tester@horizon.com")

    response = tester_client.post(f"/api/v1/requirements/{requirement_id}/analyze-change")
    assert response.status_code == 403, response.text


# --- AI QA Assistant (QA Manager Copilot) --------------------------------------------------


def test_assistant_query_is_rejected_when_ai_is_not_enabled(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    setup_admin_project_and_requirement(client, platform_admin)
    patch_provider(monkeypatch, FakeProvider())

    response = client.post("/api/v1/ai/assistant/query", json={"question": "How many test cases?"})
    assert response.status_code == 409


def test_assistant_query_answers_using_only_this_tenants_data(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    create_test_case(client, project_id, "Verify Flood Damage Exclusion Clause")
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())

    execution = run_ai(
        client,
        client.post("/api/v1/ai/assistant/query", json={"question": "Tell me about Flood Damage"}),
    )
    assert execution["agent_key"] == "qa_copilot"
    assert execution["result"]["answer"]
    calls = provider.calls_for("assistant_query")
    assert len(calls) == 1
    assert "Flood Damage" in tenant_data(calls[0]["prompt"])


def test_assistant_context_never_crosses_tenants(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    other_bootstrap = bootstrap_tenant(client, platform_admin, name="Other Insurer")
    other_client = TestClient(client.app)
    login_and_verify(
        other_client, other_bootstrap["tenant"]["id"], "admin@horizon.com", "AdminPassw0rd!"
    )
    other_project = create_project(other_client, name="Other Project")
    create_test_case(other_client, other_project["id"], "Verify Secret Underwriting Formula")

    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    create_test_case(client, project_id, "Verify Public Claims Workflow")
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())

    run_ai(
        client,
        client.post(
            "/api/v1/ai/assistant/query",
            json={"question": "Tell me about Secret Underwriting Formula"},
        ),
    )
    assert "Secret Underwriting" not in tenant_data(
        provider.calls_for("assistant_query")[0]["prompt"]
    )


def test_assistant_query_respects_tester_project_visibility(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    tenant_id, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    create_test_case(client, project_id, "Verify Restricted Admin-Only Case")
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())
    add_user(client, "tester2@horizon.com", name="Tester Two")
    tester_client = client_for(client, tenant_id, "tester2@horizon.com")

    run_ai(
        tester_client,
        tester_client.post(
            "/api/v1/ai/assistant/query",
            json={"question": "Tell me about Restricted Admin-Only Case"},
        ),
    )
    prompt = provider.calls_for("assistant_query")[-1]["prompt"]
    assert "Restricted Admin-Only" not in tenant_data(prompt)


def test_assistant_query_records_usage(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())

    run_ai(
        client,
        client.post("/api/v1/ai/assistant/query", json={"question": "How many projects exist?"}),
    )
    assert client.get("/api/v1/ai/usage").json()["data"]["total_requests"] == 1


def test_a_viewer_can_still_ask_the_assistant_but_not_generate(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    """ai.agent.run went to every role so the assistant (open to everyone before ADR-229)
    stays available; capabilities keep their own permission checks."""
    tenant_id, _, requirement_id = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider())
    add_user(client, "viewer@horizon.com", role="viewer", name="Viewer One")
    viewer = client_for(client, tenant_id, "viewer@horizon.com")

    execution = run_ai(
        viewer, viewer.post("/api/v1/ai/assistant/query", json={"question": "status?"})
    )
    assert execution["status"] == "completed"
    denied = viewer.post(f"/api/v1/requirements/{requirement_id}/generate-test-cases", json={})
    assert denied.status_code == 403


# --- AI Defect Intelligence ------------------------------------------------------------------


def test_defect_root_cause_suggestion_is_rejected_when_ai_is_not_enabled(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    defect = create_defect(client, project_id, "Payout calculated incorrectly")
    patch_provider(monkeypatch, FakeProvider())

    response = client.post(f"/api/v1/defects/{defect['id']}/ai-suggest-root-cause")
    assert response.status_code == 409


def test_defect_root_cause_suggestion_never_auto_applies(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    defect = create_defect(client, project_id, "Payout calculated incorrectly")
    enable_ai(client)
    provider = patch_provider(monkeypatch, FakeProvider())

    execution = run_ai(client, client.post(f"/api/v1/defects/{defect['id']}/ai-suggest-root-cause"))
    assert execution["agent_key"] == "defect_intelligence"
    body = execution["result"]
    assert body["category"] == "code_defect"
    assert body["reasoning"]
    assert len(provider.calls_for("suggest_root_cause")) == 1

    # The suggestion is never written to the defect itself.
    reloaded = client.get(f"/api/v1/defects/{defect['id']}").json()["data"]
    assert reloaded["root_cause"] is None


def test_defect_root_cause_suggestion_falls_back_to_other_for_invalid_category(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    defect = create_defect(client, project_id, "Payout calculated incorrectly")
    enable_ai(client)
    patch_provider(monkeypatch, FakeProvider(root_category="not_a_real_category"))

    execution = run_ai(client, client.post(f"/api/v1/defects/{defect['id']}/ai-suggest-root-cause"))
    assert execution["result"]["category"] == "other"
    assert execution["status"] == "completed_with_warnings"
