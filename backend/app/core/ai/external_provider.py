"""External model providers (ADR-236): Groq, Cloudflare Workers AI and OpenRouter.

All three speak the OpenAI chat-completions format, so one connector serves them. Nothing
here decides *whether* a request may leave the server: app/services/ai/external_routing.py
does, before a provider is ever built.

Error messages never carry the provider's response body. A body can echo the prompt, and
these messages are stored and shown to admins of every organization on the server.
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.ai.base import AIProvider, AIProviderError, AITruncatedError, JSONResult
from app.core.config import Settings, get_settings

# Reasoning models spend part of the answer budget thinking before they write.
_REASONING_ROOM = 1024


class AIExternalError(AIProviderError):
    """An external provider could not answer. Not retried on the same provider: the gateway
    moves on to the next model. `pause_seconds` is how long to leave the provider alone."""

    retryable = False

    def __init__(self, message: str, pause_seconds: float = 0.0):
        super().__init__(message)
        self.pause_seconds = pause_seconds


@dataclass(frozen=True)
class ExternalSpec:
    """One provider as configured. A limit of 0 means the provider has no such limit."""

    key: str
    label: str
    url: str
    api_key: str
    model: str
    daily_requests: int
    daily_units: int
    unit: str  # what daily_units counts: "tokens" or "neurons"

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.model and self.url)

    @property
    def display_model(self) -> str:
        """How runs and steps name this model, so it cannot be mistaken for a local one."""
        return f"{self.key}:{self.model}"


# Cloudflare bills in neurons, per million tokens (input, output). From its pricing page,
# 2026-12-30. A model not listed is counted at a deliberately high rate, so the free
# allowance is never overrun by a model we have no price for.
_NEURONS_PER_MILLION = {
    "@cf/openai/gpt-oss-120b": (31818, 68182),
    "@cf/openai/gpt-oss-20b": (18182, 27273),
}
_NEURONS_UNKNOWN = (60000, 450000)


def units_for(spec: ExternalSpec, prompt_tokens: int, completion_tokens: int) -> int:
    if spec.unit == "neurons":
        rate_in, rate_out = _NEURONS_PER_MILLION.get(spec.model, _NEURONS_UNKNOWN)
        return -(-(prompt_tokens * rate_in + completion_tokens * rate_out) // 1_000_000)
    return prompt_tokens + completion_tokens


def estimate_units(spec: ExternalSpec, prompt: str, max_tokens: int) -> int:
    """The most a call is likely to use, reserved before it is sent (about three characters
    a token is on the high side for English)."""
    return units_for(spec, len(prompt) // 3 + 1, max_tokens + _REASONING_ROOM)


def external_specs(settings: Settings | None = None) -> list[ExternalSpec]:
    """Every supported provider in the order it is tried, configured or not."""
    s = settings or get_settings()
    account = s.cloudflare_account_id.strip()
    return [
        ExternalSpec(
            key="groq",
            label="Groq",
            url="https://api.groq.com/openai/v1/chat/completions",
            api_key=s.groq_api_key.strip(),
            model=s.groq_model,
            daily_requests=s.groq_daily_requests,
            daily_units=s.groq_daily_tokens,
            unit="tokens",
        ),
        ExternalSpec(
            key="cloudflare",
            label="Cloudflare Workers AI",
            url=(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"
                if account.isalnum()
                else ""
            ),
            api_key=s.cloudflare_api_token.strip(),
            model=s.cloudflare_model,
            daily_requests=0,
            daily_units=s.cloudflare_daily_neurons,
            unit="neurons",
        ),
        ExternalSpec(
            key="openrouter",
            label="OpenRouter",
            url="https://openrouter.ai/api/v1/chat/completions",
            api_key=s.openrouter_api_key.strip(),
            # Only the free variants: any other id would be billed.
            model=s.openrouter_model if s.openrouter_model.endswith(":free") else "",
            daily_requests=s.openrouter_daily_requests,
            daily_units=0,
            unit="tokens",
        ),
    ]


def strict_schema(node: Any) -> Any:
    """The schema in the form strict mode requires: every object closed, every property
    required, and no list caps (the gateway trims long lists itself)."""
    if isinstance(node, list):
        return [strict_schema(v) for v in node]
    if not isinstance(node, dict):
        return node
    out = {k: strict_schema(v) for k, v in node.items() if k not in ("maxItems", "properties")}
    if "properties" in node:
        out["properties"] = {k: strict_schema(v) for k, v in node["properties"].items()}
        out["required"] = list(node["properties"])
        out["additionalProperties"] = False
    return out


def _retry_after(response: httpx.Response, default: float) -> float:
    try:
        seconds = float(response.headers.get("retry-after", ""))
    except ValueError:
        return default
    return min(max(seconds, 1.0), 86400.0)


class ExternalProvider(AIProvider):
    def __init__(self, spec: ExternalSpec):
        self.spec = spec
        self.name = spec.key

    def _body(self, task: str, prompt: str, schema: dict, max_tokens: int) -> dict[str, Any]:
        spec = self.spec
        body: dict[str, Any] = {
            "model": spec.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": get_settings().local_ai_temperature,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": task, "strict": True, "schema": strict_schema(schema)},
            },
        }
        budget = max_tokens + _REASONING_ROOM
        body["max_completion_tokens" if spec.key == "groq" else "max_tokens"] = budget
        if spec.key == "openrouter":
            body["reasoning"] = {"effort": "low"}
            # Only hosts that do not collect prompts, and that honour the JSON schema.
            body["provider"] = {"data_collection": "deny", "require_parameters": True}
        elif "gpt-oss" in spec.model:
            body["reasoning_effort"] = "low"
        return body

    def complete_json(
        self, *, task: str, prompt: str, schema: dict, max_tokens: int, model: str = ""
    ) -> JSONResult:
        """`model` is ignored: an external provider always uses its configured model."""
        label = self.spec.label
        try:
            response = httpx.post(
                self.spec.url,
                json=self._body(task, prompt, schema, max_tokens),
                headers={"Authorization": f"Bearer {self.spec.api_key}"},
                timeout=get_settings().ai_external_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise AIExternalError(f"{label} did not answer in time", 300) from exc
        except httpx.HTTPError as exc:
            raise AIExternalError(f"Could not reach {label}", 300) from exc

        code = response.status_code
        if code == 429:
            raise AIExternalError(f"{label} rate limit reached", _retry_after(response, 60))
        if code in (401, 402, 403):
            raise AIExternalError(f"{label} refused the API key or account (HTTP {code})", 3600)
        if code == 404:
            raise AIExternalError(f"{label} has no host for the configured model", 3600)
        if code >= 500:
            raise AIExternalError(f"{label} is unavailable (HTTP {code})", 300)
        if code != 200:
            raise AIExternalError(f"{label} rejected the request (HTTP {code})")

        try:
            payload = response.json()
            choice = payload["choices"][0]
            text = choice["message"]["content"]
            finish = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise AIExternalError(f"{label} returned an unexpected response") from exc
        try:
            data = json.loads(text)
        except (TypeError, ValueError) as exc:
            if finish == "length":
                raise AITruncatedError(f"{label}'s answer hit the token limit") from exc
            raise AIExternalError(f"{label} returned malformed output") from exc
        if not isinstance(data, dict):
            raise AIExternalError(f"{label} did not return a JSON object")
        usage = payload.get("usage") or {}
        return JSONResult(
            data=data,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )
