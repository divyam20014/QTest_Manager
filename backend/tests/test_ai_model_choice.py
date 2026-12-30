"""ADR-235: which model a capability runs on (fast or standard tier), falling back to the
standard model when the fast one is not installed."""

import tomllib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.ai import local_provider
from app.core.config import get_settings
from app.services.ai import registry
from app.services.ai.model_choice import model_for
from tests.ai_helpers import (
    FakeProvider,
    create_test_case,
    enable_ai,
    patch_provider,
    run_ai,
    setup_admin_project_and_requirement,
)

API = "/api/v1"
FAST = "qwen3:1.7b"
STANDARD = "qwen3:4b"


def _cap(tier: str) -> registry.CapabilityDef:
    return registry.CapabilityDef(
        key="x",
        name="x",
        description="x",
        target="none",
        permissions=(),
        tools=(),
        output="x",
        model_tier=tier,
    )


@pytest.fixture
def fast_configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "local_ai_model", STANDARD)
    monkeypatch.setattr(get_settings(), "local_ai_fast_model", FAST)


def test_fast_tier_uses_fast_model(fast_configured) -> None:
    assert model_for(_cap("fast")) == FAST
    assert model_for(_cap("standard")) == STANDARD


def test_empty_fast_model_means_standard(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "local_ai_model", STANDARD)
    monkeypatch.setattr(get_settings(), "local_ai_fast_model", "")
    assert model_for(_cap("fast")) == STANDARD


def _raw_agent() -> tuple[dict, dict]:
    with open(registry.AGENTS_DIR / "qa_copilot.toml", "rb") as fh:
        raw = tomllib.load(fh)
    with open(registry.AGENTS_DIR / registry.SHARED_FILE, "rb") as fh:
        shared = tomllib.load(fh)
    return raw, shared


def test_unknown_tier_is_rejected() -> None:
    raw, shared = _raw_agent()
    raw["capabilities"][0]["model_tier"] = "turbo"
    with pytest.raises(registry.AgentDefinitionError):
        registry.parse_agent(raw, shared, "qa_copilot.toml")


def test_tier_is_read_from_the_definition() -> None:
    raw, shared = _raw_agent()
    raw["capabilities"][0]["model_tier"] = "fast"
    raw["capabilities"][1].pop("model_tier", None)  # no tier given: standard
    agent = registry.parse_agent(raw, shared, "qa_copilot.toml")
    assert agent.capabilities[0].model_tier == "fast"
    assert agent.capabilities[1].model_tier == "standard"
    assert agent.to_json()["capabilities"][0]["model_tier"] == "fast"


def test_pinned_version_without_tier_is_standard() -> None:
    raw, shared = _raw_agent()
    agent = registry.parse_agent(raw, shared, "qa_copilot.toml")
    stored = agent.to_json()
    for cap in stored["capabilities"]:
        cap.pop("model_tier", None)
    version = SimpleNamespace(definition=stored, content_hash=agent.content_hash)
    rebuilt = registry.definition_from_version(version)
    assert all(c.model_tier == "standard" for c in rebuilt.capabilities)


def _review_ready(client: TestClient, platform_admin: dict, monkeypatch, fake: FakeProvider):
    _, project_id, _ = setup_admin_project_and_requirement(client, platform_admin)
    enable_ai(client)
    patch_provider(monkeypatch, fake)
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    return case


def _route_review_to_fast(monkeypatch) -> None:
    # No shipped capability is on the fast tier yet (Task 6 assigns them), so route the
    # review capability to it here; model_for itself is tested above.
    def fake_model_for(cap):
        return FAST if cap.key == "review_test_case" else STANDARD

    monkeypatch.setattr("app.services.ai.runtime.model_for", fake_model_for)
    monkeypatch.setattr("app.services.ai.executions.model_for", fake_model_for)


def test_fast_model_missing_falls_back_to_standard(
    client: TestClient, platform_admin: dict, monkeypatch, fast_configured
) -> None:
    fake = FakeProvider(missing_models={FAST})
    case = _review_ready(client, platform_admin, monkeypatch, fake)
    _route_review_to_fast(monkeypatch)
    execution = run_ai(client, client.post(f"{API}/test-cases/{case['id']}/ai-review"))
    assert execution["status"] == "completed", execution
    model_steps = [s for s in execution["steps"] if s["kind"] == "model_call"]
    assert [(s["status"], s["model"]) for s in model_steps] == [
        ("failed", FAST),
        ("succeeded", STANDARD),
    ]
    assert FAST in model_steps[0]["error"]
    assert [c["model"] for c in fake.calls] == [FAST, STANDARD]


def test_standard_model_missing_still_fails_at_once(
    client: TestClient, platform_admin: dict, monkeypatch, fast_configured
) -> None:
    fake = FakeProvider(missing_models={STANDARD})
    case = _review_ready(client, platform_admin, monkeypatch, fake)
    execution = run_ai(client, client.post(f"{API}/test-cases/{case['id']}/ai-review"))
    assert execution["status"] == "failed"
    assert "not installed" in execution["error"]
    assert len(fake.calls) == 1


def test_execution_records_routed_model(
    client: TestClient, platform_admin: dict, monkeypatch, fast_configured
) -> None:
    case = _review_ready(client, platform_admin, monkeypatch, FakeProvider())
    _route_review_to_fast(monkeypatch)
    response = client.post(f"{API}/test-cases/{case['id']}/ai-review")
    assert response.status_code == 202, response.text
    assert response.json()["data"]["model"] == FAST
    execution = run_ai(client, response)
    model_steps = [s for s in execution["steps"] if s["kind"] == "model_call"]
    assert [s["model"] for s in model_steps] == [FAST]


def test_model_status_reports_fast_model(monkeypatch, fast_configured) -> None:
    class _Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"models": [{"name": STANDARD}]}

    monkeypatch.setattr(local_provider.httpx, "get", lambda *a, **k: _Resp())
    status = local_provider.model_status()
    assert status["model_installed"] is True
    assert status["fast_model"] == FAST
    assert status["fast_model_installed"] is False


def test_model_status_without_fast_model(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "local_ai_fast_model", "")
    monkeypatch.setattr(
        local_provider.httpx,
        "get",
        lambda *a, **k: (_ for _ in ()).throw(local_provider.httpx.ConnectError("down")),
    )
    status = local_provider.model_status()
    assert status["fast_model"] is None
    assert status["fast_model_installed"] is None


# --- output budgets and the truncation retry (ADR-235) -------------------------------------------

TASKS = {
    "generate_test_cases",
    "review_test_case",
    "analyze_requirement_change",
    "assistant_query",
    "suggest_root_cause",
    "qa_status_report",
    "analyze_defect",
    "domain_check",
    "answer_domain_question",
    "find_document_fields",
    "explain_premium",
    "extract_requirements",
}


def test_every_task_has_a_budget() -> None:
    from app.services.ai.model_choice import TASK_MAX_TOKENS, max_tokens_for

    assert set(TASK_MAX_TOKENS) == TASKS
    assert all(max_tokens_for(t) > 0 for t in TASKS)
    with pytest.raises(KeyError):
        max_tokens_for("not_a_task")


def test_truncated_answer_retries_with_double_budget(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    from app.services.ai.model_choice import max_tokens_for

    fake = FakeProvider(truncate_tasks={"review_test_case"})
    case = _review_ready(client, platform_admin, monkeypatch, fake)
    execution = run_ai(client, client.post(f"{API}/test-cases/{case['id']}/ai-review"))
    assert execution["status"] == "completed", execution
    budget = max_tokens_for("review_test_case")
    assert [c["max_tokens"] for c in fake.calls_for("review_test_case")] == [budget, 2 * budget]


def test_local_provider_raises_truncated_on_length(monkeypatch) -> None:
    from app.core.ai.base import AITruncatedError

    class _Resp:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"done_reason": "length", "message": {"content": '{"items": ['}}

    monkeypatch.setattr(local_provider.httpx, "post", lambda *a, **k: _Resp())
    with pytest.raises(AITruncatedError, match="token limit"):
        local_provider._chat_json("p", {}, max_tokens=10, model=STANDARD)


# --- leaner answers: list caps in the schema, trimmed after validation (ADR-235) ----------------


def test_schema_carries_list_caps() -> None:
    from app.core.ai import prompts

    assert prompts.ReviewOut.model_json_schema()["properties"]["items"]["maxItems"] == 5
    assert prompts.REVIEW_SCHEMA["properties"]["items"]["maxItems"] == 5
    report = prompts.STATUS_REPORT_SCHEMA["properties"]
    assert report["risks"]["maxItems"] == 3
    assert report["actions"]["maxItems"] == 3
    case = prompts.GENERATE_SCHEMA["properties"]["items"]["items"]["properties"]
    assert case["steps"]["maxItems"] == 5
    # Acceptance criteria are requirement content: never capped (final review, ADR-235).
    extracted = prompts.EXTRACT_SCHEMA["properties"]["items"]["items"]["properties"]
    assert "maxItems" not in extracted["acceptance_criteria"]


def test_extracted_acceptance_criteria_are_kept_whole() -> None:
    from app.core.ai import prompts

    six = [f"criterion {i}" for i in range(6)]
    item = {
        "ref": "",
        "title": "Quote blocked",
        "description": "d",
        "acceptance_criteria": six,
        "page": 1,
        "rule_topics": [],
    }
    answer = prompts.cap_lists(prompts.ExtractOut.model_validate({"items": [item]}))
    assert answer.items[0].acceptance_criteria == six
    assert "at most 4 conditions" not in prompts.build_extract_prompt("text", [1])


def test_longer_list_still_validates_then_trims() -> None:
    from app.core.ai import prompts

    seven = [{"category": "clarity", "message": f"m{i}"} for i in range(7)]
    answer = prompts.ReviewOut.model_validate({"items": seven})
    assert len(answer.items) == 7
    trimmed = prompts.cap_lists(answer)
    assert [i.message for i in trimmed.items] == ["m0", "m1", "m2", "m3", "m4"]

    step = {"action": "a", "expected": "e"}
    case = {
        "title": "Quote blocked",
        "description": "d",
        "scenario_type": "Positive",
        "preconditions": "p",
        "test_data": "t",
        "expected_result": "r",
        "steps": [step] * 8,
    }
    generated = prompts.cap_lists(prompts.GenerateOut.model_validate({"items": [case] * 4}))
    assert len(generated.items) == 4  # the case count is capped by the request, not here
    assert all(len(c.steps) == 5 for c in generated.items)


def test_prompts_state_limits() -> None:
    from app.core.ai import prompts

    review = prompts.build_review_prompt("t", "d", [])
    assert "at most 5" in review
    assert "at most 25 words" in review
    assert "at most 4 sentences" in prompts.build_assistant_prompt("q", "c")
    assert "at most 3 sentences" in prompts.build_explanation_prompt("s", "t")
    assert "at most 3 sentences" in prompts.build_status_report_prompt("s", "f")
    assert prompts.PROMPT_VERSION == "2026-12-30.1"


def test_gateway_trims_long_lists(client: TestClient, platform_admin: dict, monkeypatch) -> None:
    seven = [{"category": "clarity", "message": f"Issue number {i}"} for i in range(7)]
    fake = FakeProvider(suggestions=seven)
    case = _review_ready(client, platform_admin, monkeypatch, fake)
    execution = run_ai(client, client.post(f"{API}/test-cases/{case['id']}/ai-review"))
    assert execution["status"] == "completed", execution
    assert len(execution["result"]["suggestions"]) == 5


def test_shipped_fast_capabilities() -> None:
    """The capabilities that passed the fast-model gate (AI_PERFORMANCE.md, Phase 7). Moving
    one needs its eval re-run on both models first."""
    fast = {
        c.key
        for agent in registry.load_definitions().values()
        for c in agent.capabilities
        if c.model_tier == "fast"
    }
    assert fast == {
        "assistant_query",
        "qa_status_report",
        "analyze_requirement_change",
        "suggest_root_cause",
        "validate_premium",
        "compare_insurer_quotes",
    }
