"""ADR-228: the local model provider (Ollama HTTP API), with the network faked.

Covers `complete_json` (ADR-229): the request it sends (schema-constrained JSON, model,
limits), the answer it returns, and the failure paths: unreachable server, timeout,
model not installed (not retryable), non-200, malformed or cut-off output. None of these
may raise anything but AIProviderError. Checking an answer against a capability's
contract is the gateway's job (tests/test_ai_platform.py), and the output contracts
are checked here against what the model is constrained to.
"""

import json

import httpx
import pytest

from app.core.ai import local_provider, prompts
from app.core.ai.base import AIModelMissingError, AIProviderError
from app.core.ai.local_provider import LocalProvider, model_status
from app.core.ai.registry import get_provider


class _Response:
    def __init__(self, status_code: int = 200, payload: object = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text or json.dumps(payload)

    def json(self) -> object:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _answer(content: object, **extra: object) -> _Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return _Response(
        payload={
            "message": {"role": "assistant", "content": text},
            "prompt_eval_count": 120,
            "eval_count": 80,
            "done_reason": "stop",
            **extra,
        }
    )


@pytest.fixture
def sent(monkeypatch):
    """Captures the request bodies and returns the queued responses in order."""
    calls: list[dict] = []
    queue: list[object] = []

    def fake_post(url, json=None, timeout=None):  # noqa: A002 - mirrors httpx's keyword
        calls.append({"url": url, "json": json, "timeout": timeout})
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(local_provider.httpx, "post", fake_post)
    return calls, queue


def test_registry_knows_only_the_local_provider() -> None:
    assert isinstance(get_provider("local"), LocalProvider)
    with pytest.raises(ValueError):
        get_provider("gemini")


def _complete(schema: dict | None = None, max_tokens: int = 500):
    return LocalProvider().complete_json(
        task="t",
        prompt="p",
        schema=schema or prompts.ASSISTANT_SCHEMA,
        max_tokens=max_tokens,
        model=local_provider.get_settings().local_ai_model,
    )


def test_complete_json_returns_the_answer_and_sends_a_schema_constrained_request(sent) -> None:
    calls, queue = sent
    queue.append(_answer({"items": [{"title": "Quote blocked", "description": "d", "steps": []}]}))
    result = _complete(prompts.GENERATE_SCHEMA, max_tokens=1500)
    assert result.data["items"][0]["title"] == "Quote blocked"
    assert (result.prompt_tokens, result.completion_tokens, result.total_tokens) == (120, 80, 200)

    body = calls[0]["json"]
    assert calls[0]["url"].endswith("/api/chat")
    assert body["format"] == prompts.GENERATE_SCHEMA
    assert body["messages"] == [{"role": "user", "content": "p"}]
    assert body["stream"] is False
    assert body["options"]["num_predict"] == 1500
    assert body["think"] is False  # default: qwen3 thinking off (ADR-228)


def test_think_flag_is_left_out_when_unset(sent, monkeypatch) -> None:
    calls, queue = sent
    settings = local_provider.get_settings()
    monkeypatch.setattr(settings, "local_ai_think", None)
    queue.append(_answer({"answer": "ok"}))
    _complete()
    assert "think" not in calls[0]["json"]


def test_output_contracts_accept_what_their_schemas_allow() -> None:
    """The schema the model is held to and the model that checks the answer are one
    thing: a sample answer valid for each schema validates."""
    samples = [
        (
            prompts.GenerateOut,
            prompts.GENERATE_SCHEMA,
            {
                "items": [
                    {
                        "title": "t",
                        "description": "d",
                        "scenario_type": "Positive",
                        "preconditions": "p",
                        "test_data": "x",
                        "expected_result": "r",
                        "steps": [{"action": "a", "expected": "e"}],
                    }
                ]
            },
        ),
        (
            prompts.ReviewOut,
            prompts.REVIEW_SCHEMA,
            {"items": [{"category": "clarity", "message": "m"}]},
        ),
        (
            prompts.ChangeImpactOut,
            prompts.CHANGE_IMPACT_SCHEMA,
            {"items": [{"index": 1, "needs_review": True, "reason": "r"}]},
        ),
        (prompts.AssistantOut, prompts.ASSISTANT_SCHEMA, {"answer": "a"}),
    ]
    for contract, schema, sample in samples:
        contract.model_validate(sample)
        assert schema["type"] == "object"
        assert set(schema["required"]) == set(sample)
        assert "$ref" not in json.dumps(schema) and "$defs" not in schema
    item = prompts.GENERATE_SCHEMA["properties"]["items"]["items"]
    assert set(item["properties"]) == {
        "title",
        "description",
        "scenario_type",
        "preconditions",
        "test_data",
        "expected_result",
        "steps",
    }
    assert item["properties"]["scenario_type"]["enum"] == ["Positive", "Negative", "Edge"]


def test_root_cause_schema_limits_the_category_to_the_taxonomy() -> None:
    schema = prompts.root_cause_schema(["a", "b"])
    assert schema["properties"]["category"]["enum"] == ["a", "b"]


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (httpx.ConnectError("refused"), "Could not reach"),
        (httpx.ReadTimeout("slow"), "did not answer within"),
        (_Response(404, {"error": "model not found"}), "is not installed"),
        (_Response(500, {"error": "boom"}), "HTTP 500"),
        (_Response(200, ValueError("not json"), text="<html>"), "malformed output"),
        (_answer("{not json"), "malformed output"),
        (_answer('{"items": [', done_reason="length"), "cut off"),
        (_answer(["a", "list"]), "did not return a JSON object"),
    ],
)
def test_failures_become_provider_errors(sent, failure, message) -> None:
    _, queue = sent
    queue.append(failure)
    with pytest.raises(AIProviderError, match=message):
        _complete()


def test_only_a_missing_model_is_marked_not_worth_retrying(sent) -> None:
    _, queue = sent
    queue.append(_Response(404, {"error": "model not found"}))
    with pytest.raises(AIModelMissingError) as missing:
        _complete()
    assert missing.value.retryable is False
    queue.append(httpx.ReadTimeout("slow"))
    with pytest.raises(AIProviderError) as slow:
        _complete()
    assert slow.value.retryable is True


def test_model_status_reports_reachability_and_installation(monkeypatch) -> None:
    model = local_provider.get_settings().local_ai_model
    monkeypatch.setattr(
        local_provider.httpx,
        "get",
        lambda url, timeout=None: _Response(200, {"models": [{"name": model}]}),
    )
    assert model_status()["reachable"] is True
    assert model_status()["model_installed"] is True

    monkeypatch.setattr(
        local_provider.httpx, "get", lambda url, timeout=None: _Response(200, {"models": []})
    )
    assert model_status()["model_installed"] is False

    def down(url, timeout=None):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(local_provider.httpx, "get", down)
    status = model_status()
    assert status["reachable"] is False and status["model_installed"] is False
