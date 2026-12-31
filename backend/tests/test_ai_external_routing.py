"""ADR-236: external models for test case and defect tasks: who may use them, what they are
sent, their daily allowance, and the way back to the local model. No test calls a real one."""

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.ai import external_provider, prompts
from app.core.ai.base import AIProviderError, AITruncatedError, JSONResult
from app.core.ai.external_provider import AIExternalError, ExternalProvider, external_specs
from app.core.config import get_settings
from app.services.ai import external_routing, registry
from tests.ai_helpers import (
    FakeProvider,
    add_user,
    client_for,
    create_defect,
    create_test_case,
    enable_ai,
    patch_provider,
    run_ai,
    setup_admin_project_and_requirement,
)

API = "/api/v1"
ALL_TASKS = ("generate_test_cases", "review_test_case", "analyze_defect")
SECRET = "gsk_never_show_this_key"


@pytest.fixture(autouse=True)
def _clean_state(owner_engine):
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM ai_provider_state"))


@pytest.fixture
def groq(monkeypatch):
    """Groq has a key and passed the quality check for every task that may go out."""
    s = get_settings()
    monkeypatch.setattr(s, "groq_api_key", SECRET)
    monkeypatch.setattr(s, "ai_external_approved", ",".join(f"groq:{t}" for t in ALL_TASKS))
    return s


@pytest.fixture
def groq_and_cloudflare(groq, monkeypatch):
    monkeypatch.setattr(groq, "cloudflare_account_id", "abc123")
    monkeypatch.setattr(groq, "cloudflare_api_token", "cf-token")
    both = [f"{p}:{t}" for p in ("groq", "cloudflare") for t in ALL_TASKS]
    monkeypatch.setattr(groq, "ai_external_approved", ",".join(both))
    return groq


def _patch_external(monkeypatch, fakes: dict[str, FakeProvider]) -> None:
    monkeypatch.setattr(external_routing, "provider_for", lambda spec: fakes[spec.key])


def _allow(client: TestClient, on: bool = True) -> None:
    response = client.patch(f"{API}/settings", json={"ai_external_allowed": on})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ai_external_allowed"] is on


def _setup(client, platform_admin, monkeypatch, *, allow: bool = True):
    tenant_id, project_id, requirement_id = setup_admin_project_and_requirement(
        client, platform_admin
    )
    enable_ai(client)
    if allow:
        _allow(client)
    local = patch_provider(monkeypatch, FakeProvider())
    return SimpleNamespace(
        tenant_id=tenant_id, project_id=project_id, requirement_id=requirement_id, local=local
    )


def _review(client: TestClient, project_id: str) -> dict:
    case = create_test_case(client, project_id, "Verify ACV Calculation")
    return run_ai(client, client.post(f"{API}/test-cases/{case['id']}/ai-review"))


def _model_steps(execution: dict) -> list[tuple[str, str]]:
    return [(s["status"], s["model"]) for s in execution["steps"] if s["kind"] == "model_call"]


def _state(owner_engine, provider: str = "groq"):
    with owner_engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM ai_provider_state WHERE provider = :p"), {"p": provider}
        ).first()


GROQ_MODEL = "groq:openai/gpt-oss-120b"
CF_MODEL = "cloudflare:@cf/openai/gpt-oss-120b"
LOCAL = "qwen3:4b"


# --- what may leave the server -----------------------------------------------------------------


def test_only_test_case_and_defect_capabilities_may_go_out() -> None:
    """Widening this list is a privacy decision (ADR-236), not a refactoring."""
    assert external_routing.EXTERNAL_CAPABILITIES == {t: t for t in ALL_TASKS}


def test_every_other_capability_stays_local_whatever_is_configured(
    client, platform_admin, monkeypatch, groq, db_session
) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    every_task = {
        "generate_test_cases", "review_test_case", "analyze_requirement_change",
        "assistant_query", "suggest_root_cause", "qa_status_report", "analyze_defect",
        "domain_check", "answer_domain_question", "find_document_fields", "explain_premium",
        "extract_requirements",
    }  # fmt: skip
    monkeypatch.setattr(groq, "ai_external_approved", ",".join(f"groq:{t}" for t in every_task))
    keys = {c.key for a in registry.load_definitions().values() for c in a.capabilities}
    allowed = {
        (key, task)
        for key in keys
        for task in every_task
        if external_routing.candidates(db_session, org.tenant_id, key, task, consulted=False)
    }
    assert allowed == {(t, t) for t in ALL_TASKS}
    # The BRD workflow writes test cases too; its text comes from the BRD, so it stays local.
    assert not external_routing.candidates(
        db_session, org.tenant_id, "brd_to_drafts", "generate_test_cases", consulted=False
    )
    assert not external_routing.candidates(
        db_session, org.tenant_id, "generate_test_cases", "generate_test_cases", consulted=True
    )


def test_off_by_default_nothing_goes_out(client, platform_admin, monkeypatch, groq) -> None:
    org = _setup(client, platform_admin, monkeypatch, allow=False)
    outside = FakeProvider()
    _patch_external(monkeypatch, {"groq": outside})
    execution = _review(client, org.project_id)
    assert _model_steps(execution) == [("succeeded", LOCAL)]
    assert outside.calls == []


def test_not_used_until_the_quality_check_is_approved(
    client, platform_admin, monkeypatch, groq
) -> None:
    monkeypatch.setattr(groq, "ai_external_approved", "groq:generate_test_cases, groq:, bad")
    org = _setup(client, platform_admin, monkeypatch)
    outside = FakeProvider()
    _patch_external(monkeypatch, {"groq": outside})
    assert _model_steps(_review(client, org.project_id)) == [("succeeded", LOCAL)]
    assert outside.calls == []


def test_switching_it_off_stops_a_queued_run(client, platform_admin, monkeypatch, groq) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    outside = FakeProvider()
    _patch_external(monkeypatch, {"groq": outside})
    case = create_test_case(client, org.project_id, "Verify ACV Calculation")
    queued = client.post(f"{API}/test-cases/{case['id']}/ai-review")
    _allow(client, False)
    assert _model_steps(run_ai(client, queued)) == [("succeeded", LOCAL)]
    assert outside.calls == []


def test_switching_it_off_between_providers_stops_the_next_one(
    client, platform_admin, monkeypatch, groq_and_cloudflare, owner_engine
) -> None:
    org = _setup(client, platform_admin, monkeypatch)

    class _SwitchesOff(FakeProvider):
        def complete_json(self, **kwargs) -> JSONResult:
            with owner_engine.begin() as conn:
                conn.execute(text("UPDATE tenants SET ai_external_allowed = false"))
            raise AIExternalError("Groq is unavailable (HTTP 503)", 300)

    second = FakeProvider()
    _patch_external(monkeypatch, {"groq": _SwitchesOff(), "cloudflare": second})
    assert _model_steps(_review(client, org.project_id)) == [
        ("failed", GROQ_MODEL),
        ("succeeded", LOCAL),
    ]
    assert second.calls == []


def test_setting_needs_the_settings_permission_and_is_audited(
    client, platform_admin, monkeypatch, owner_engine
) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    add_user(client, "tester@horizon.com")
    tester = client_for(client, org.tenant_id, "tester@horizon.com")
    refused = tester.patch(f"{API}/settings", json={"ai_external_allowed": False})
    assert refused.status_code == 403
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text("SELECT metadata FROM audit_logs WHERE action = 'tenant.settings_updated'")
        ).all()
    assert {"from": False, "to": True} in [r[0].get("ai_external_allowed") for r in rows]


# --- routing and fallback ------------------------------------------------------------------------


def test_each_allowed_task_uses_the_external_model(
    client, platform_admin, monkeypatch, groq, owner_engine
) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    outside = FakeProvider()
    _patch_external(monkeypatch, {"groq": outside})
    defect = create_defect(client, org.project_id, "Renewal payment fails")
    runs = [
        _review(client, org.project_id),
        run_ai(
            client,
            client.post(
                f"{API}/requirements/{org.requirement_id}/generate-test-cases",
                json={"max_cases": 2},
            ),
        ),
        run_ai(client, client.post(f"{API}/ai/defects/{defect['id']}/analyze")),
    ]
    for execution in runs:
        assert execution["status"].startswith("completed"), execution
        assert _model_steps(execution) == [("succeeded", GROQ_MODEL)]
        assert execution["model"] == GROQ_MODEL  # the run history names who answered
    assert org.local.calls == []
    assert {c["task"] for c in outside.calls} == set(ALL_TASKS)
    with owner_engine.connect() as conn:
        providers = (
            conn.execute(text("SELECT DISTINCT provider FROM ai_usage_logs")).scalars().all()
        )
        audited = (
            conn.execute(
                text(
                    "SELECT metadata->>'provider' FROM audit_logs WHERE action = 'ai.test_case_reviewed'"
                )
            )
            .scalars()
            .all()
        )
    assert providers == ["groq"]
    assert audited == ["groq"]


def test_copilot_question_stays_local(client, platform_admin, monkeypatch, groq) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    outside = FakeProvider()
    _patch_external(monkeypatch, {"groq": outside})
    execution = run_ai(
        client,
        client.post(f"{API}/ai/assistant/query", json={"question": "Which test cases cover ACV?"}),
    )
    assert _model_steps(execution) == [("succeeded", LOCAL)]
    assert outside.calls == []
    assert len(org.local.calls) == 1


def test_failure_tries_the_next_provider_then_local(
    client, platform_admin, monkeypatch, groq_and_cloudflare
) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    _patch_external(monkeypatch, {"groq": FakeProvider(raises=True), "cloudflare": FakeProvider()})
    assert _model_steps(_review(client, org.project_id)) == [
        ("failed", GROQ_MODEL),
        ("succeeded", CF_MODEL),
    ]
    _patch_external(
        monkeypatch, {"groq": FakeProvider(raises=True), "cloudflare": FakeProvider(malformed=True)}
    )
    execution = _review(client, org.project_id)
    assert execution["status"] == "completed", execution
    assert _model_steps(execution) == [
        ("failed", GROQ_MODEL),
        ("failed", CF_MODEL),
        ("succeeded", LOCAL),
    ]
    assert execution["model"] == LOCAL


def test_cut_off_answer_gets_one_more_try_with_double_the_budget(
    client, platform_admin, monkeypatch, groq
) -> None:
    org = _setup(client, platform_admin, monkeypatch)
    outside = FakeProvider(truncate_tasks={"review_test_case"})
    _patch_external(monkeypatch, {"groq": outside})
    execution = _review(client, org.project_id)
    assert _model_steps(execution) == [("failed", GROQ_MODEL), ("succeeded", GROQ_MODEL)]
    first, second = (c["max_tokens"] for c in outside.calls)
    assert second == 2 * first


def test_fast_local_model_hands_a_bad_answer_to_the_standard_one(
    client, platform_admin, monkeypatch
) -> None:
    org = _setup(client, platform_admin, monkeypatch, allow=False)
    monkeypatch.setattr(get_settings(), "local_ai_fast_model", "qwen3:1.7b")

    class _FastIsBad(FakeProvider):
        def complete_json(self, **kwargs) -> JSONResult:
            if kwargs["model"] == "qwen3:1.7b":
                self.calls.append(kwargs)
                raise AIProviderError("The local AI model did not answer within 300 seconds")
            return super().complete_json(**kwargs)

    patch_provider(monkeypatch, _FastIsBad())
    execution = run_ai(
        client,
        client.post(f"{API}/ai/assistant/query", json={"question": "Which test cases cover ACV?"}),
    )
    assert org.tenant_id
    assert _model_steps(execution) == [("failed", "qwen3:1.7b"), ("succeeded", LOCAL)]


# --- allowance and pauses --------------------------------------------------------------------------


def test_daily_limit_skips_the_provider(client, platform_admin, monkeypatch, groq) -> None:
    monkeypatch.setattr(groq, "groq_daily_requests", 1)
    org = _setup(client, platform_admin, monkeypatch)
    outside = FakeProvider()
    _patch_external(monkeypatch, {"groq": outside})
    assert _model_steps(_review(client, org.project_id)) == [("succeeded", GROQ_MODEL)]
    assert _model_steps(_review(client, org.project_id)) == [
        ("skipped", GROQ_MODEL),
        ("succeeded", LOCAL),
    ]
    assert len(outside.calls) == 1


def test_rate_limit_pauses_the_provider(
    client, platform_admin, monkeypatch, groq, owner_engine
) -> None:
    org = _setup(client, platform_admin, monkeypatch)

    class _Limited(FakeProvider):
        def complete_json(self, **kwargs) -> JSONResult:
            self.calls.append(kwargs)
            raise AIExternalError("Groq rate limit reached", 120)

    outside = _Limited()
    _patch_external(monkeypatch, {"groq": outside})
    assert _model_steps(_review(client, org.project_id))[0] == ("failed", GROQ_MODEL)
    assert _model_steps(_review(client, org.project_id))[0] == ("skipped", GROQ_MODEL)
    assert len(outside.calls) == 1

    status = client.get(f"{API}/ai/status").json()["data"]["external"][0]
    assert status["state"] == "paused"
    assert status["last_error"] == "Groq rate limit reached"

    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE ai_provider_state SET paused_until = now() - interval '1 s'"))
    _patch_external(monkeypatch, {"groq": FakeProvider()})
    assert _model_steps(_review(client, org.project_id)) == [("succeeded", GROQ_MODEL)]
    assert _state(owner_engine).last_error is None


def test_allowance_is_settled_to_real_use_and_resets_each_day(groq, owner_engine) -> None:
    spec = external_specs()[0]
    reserved = external_routing.reserve(spec, "x" * 300, 200)
    assert reserved == 101 + 200 + 1024
    external_routing.record_success(spec, reserved, 40)
    assert (_state(owner_engine).requests, _state(owner_engine).units) == (1, 40)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE ai_provider_state SET day = day - 1, requests = 100"))
    assert external_routing.reserve(spec, "x" * 300, 200) is not None
    assert _state(owner_engine).requests == 1


def test_call_that_could_pass_the_free_allowance_is_not_sent(groq, monkeypatch) -> None:
    monkeypatch.setattr(groq, "groq_daily_tokens", 1000)
    assert external_routing.reserve(external_specs()[0], "x" * 300, 200) is None


def test_concurrent_reservations_never_pass_the_limit(groq, monkeypatch, owner_engine) -> None:
    monkeypatch.setattr(groq, "groq_daily_requests", 5)
    spec = external_specs()[0]
    with ThreadPoolExecutor(8) as pool:
        taken = list(pool.map(lambda _: external_routing.reserve(spec, "x", 10), range(20)))
    assert sum(1 for t in taken if t is not None) == 5
    assert _state(owner_engine).requests == 5


def test_shared_state_has_no_place_for_tenant_data(owner_engine) -> None:
    """The table has no row-level security, so it must never gain a tenant's id or text."""
    with owner_engine.connect() as conn:
        columns = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'ai_provider_state'"
            )
        ).scalars()
        assert set(columns) == {
            "provider", "model", "day", "requests", "units",
            "paused_until", "last_error", "last_error_at", "last_success_at",
        }  # fmt: skip


def test_status_shows_state_and_never_the_key(client, platform_admin, monkeypatch, groq) -> None:
    _setup(client, platform_admin, monkeypatch)
    response = client.get(f"{API}/ai/status")
    assert SECRET not in response.text
    by_key = {p["provider"]: p for p in response.json()["data"]["external"]}
    assert by_key["groq"]["state"] == "ready"
    assert by_key["groq"]["requests_left"] == 100
    assert by_key["groq"]["approved_tasks"] == sorted(ALL_TASKS)
    assert by_key["cloudflare"]["state"] == "not_configured"
    monkeypatch.setattr(groq, "ai_external_approved", "")
    after = client.get(f"{API}/ai/status").json()["data"]["external"]
    assert after[0]["state"] == "not_approved"


# --- the connector -----------------------------------------------------------------------------------


def _respond(monkeypatch, status: int = 200, body: dict | None = None, headers=None, exc=None):
    sent: list[dict] = []

    def post(url, **kwargs):
        sent.append({"url": url, **kwargs})
        if exc is not None:
            raise exc
        return httpx.Response(status, json=body or {}, headers=headers or {})

    monkeypatch.setattr(external_provider.httpx, "post", post)
    return sent


def _answer(content: str, finish: str = "stop") -> dict:
    return {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }


def _ask(spec):
    return ExternalProvider(spec).complete_json(
        task="review_test_case",
        prompt="SECRET PROMPT",
        schema=prompts.REVIEW_SCHEMA,
        max_tokens=200,
    )


def test_connector_sends_strict_json_and_reads_the_answer(monkeypatch, groq) -> None:
    sent = _respond(monkeypatch, body=_answer('{"items": []}'))
    result = _ask(external_specs()[0])
    assert (result.data, result.prompt_tokens, result.completion_tokens) == ({"items": []}, 11, 7)
    call = sent[0]
    assert call["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}"
    schema = call["json"]["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert "maxItems" not in json.dumps(schema)
    items = schema["schema"]["properties"]["items"]["items"]
    assert items["additionalProperties"] is False
    assert items["required"] == ["category", "message"]


@pytest.mark.parametrize(
    ("status", "headers", "pause"),
    [
        (429, {"retry-after": "7"}, 7),
        (429, {"retry-after": "soon"}, 60),
        (429, {"retry-after": "9999999"}, 86400),
        (401, {}, 3600),
        (404, {}, 3600),
        (503, {}, 300),
        (400, {}, 0),
    ],
)
def test_connector_errors_pause_and_never_repeat_the_body(
    monkeypatch, groq, status, headers, pause
) -> None:
    _respond(monkeypatch, status, {"error": "SECRET PROMPT was rejected"}, headers)
    with pytest.raises(AIExternalError) as caught:
        _ask(external_specs()[0])
    assert caught.value.pause_seconds == pause
    assert "SECRET" not in str(caught.value)
    assert SECRET not in str(caught.value)


def test_connector_timeout_and_bad_answers(monkeypatch, groq) -> None:
    spec = external_specs()[0]
    _respond(monkeypatch, exc=httpx.ReadTimeout("slow"))
    with pytest.raises(AIExternalError, match="in time"):
        _ask(spec)
    _respond(monkeypatch, body=_answer('{"items": [', "length"))
    with pytest.raises(AITruncatedError):
        _ask(spec)
    for body in (_answer("not json"), _answer("[]"), _answer(None), {"choices": []}):  # type: ignore[arg-type]
        _respond(monkeypatch, body=body)
        with pytest.raises(AIExternalError):
            _ask(spec)


def test_openrouter_is_free_only_and_refuses_data_collection(monkeypatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "openrouter_api_key", "or-key")
    monkeypatch.setattr(s, "openrouter_model", "openai/gpt-5")
    assert external_specs()[2].configured is False
    monkeypatch.setattr(s, "openrouter_model", "z-ai/glm-5.3:free")
    sent = _respond(monkeypatch, body=_answer('{"items": []}'))
    _ask(external_specs()[2])
    assert sent[0]["json"]["provider"] == {"data_collection": "deny", "require_parameters": True}


def test_cloudflare_account_id_cannot_change_the_address(monkeypatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "cloudflare_api_token", "t")
    monkeypatch.setattr(s, "cloudflare_account_id", "../../evil")
    assert external_specs()[1].configured is False
    monkeypatch.setattr(s, "cloudflare_account_id", "abc123")
    spec = external_specs()[1]
    assert spec.url.startswith("https://api.cloudflare.com/client/v4/accounts/abc123/ai/")
    assert external_provider.units_for(spec, 1_000_000, 0) == 31818
