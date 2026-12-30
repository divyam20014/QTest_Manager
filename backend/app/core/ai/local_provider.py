"""Local model provider (ADR-228): talks to an Ollama server over its HTTP API.

Replaces the Gemini provider. No API key: the model runs on the organization's
own server (the `ollama` Docker service), so documents never leave it.

Every call asks Ollama for schema-constrained JSON (`format` = a JSON Schema), so
the model can only produce output of the requested shape. The answer is still
parsed here (a truncated or empty answer becomes AIProviderError) and validated
against the capability's contract by the AI gateway (ADR-229).
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.ai.base import (
    AIModelMissingError,
    AIProvider,
    AIProviderError,
    AITruncatedError,
    JSONResult,
)
from app.core.config import get_settings


@dataclass
class _Usage:
    prompt_tokens: int
    completion_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


def _chat_json(prompt: str, schema: dict, *, max_tokens: int, model: str) -> tuple[dict, _Usage]:
    settings = get_settings()
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": schema,
        "options": {
            "temperature": settings.local_ai_temperature,
            "num_ctx": settings.local_ai_num_ctx,
            "num_predict": max_tokens,
        },
    }
    if settings.local_ai_think is not None:
        # Only sent when configured: models without a thinking mode reject the flag.
        body["think"] = settings.local_ai_think

    try:
        response = httpx.post(
            f"{settings.local_ai_base_url.rstrip('/')}/api/chat",
            json=body,
            timeout=settings.ai_request_timeout_seconds,
        )
    except httpx.TimeoutException as exc:
        limit = settings.ai_request_timeout_seconds
        message = f"The local AI model did not answer within {limit:g} seconds"
        raise AIProviderError(message) from exc
    except httpx.HTTPError as exc:
        raise AIProviderError(f"Could not reach the local AI model server: {exc}") from exc

    if response.status_code == 404:
        raise AIModelMissingError(
            f"The local AI model '{model}' is not installed on the model server"
        )
    if response.status_code != 200:
        raise AIProviderError(
            f"The local AI model server returned HTTP {response.status_code}: {response.text[:300]}"
        )

    payload: Any = None
    try:
        payload = response.json()
        text = payload["message"]["content"]
        parsed = json.loads(text)
    except (KeyError, TypeError, ValueError) as exc:  # JSONDecodeError is a ValueError
        if isinstance(payload, dict) and payload.get("done_reason") == "length":
            raise AITruncatedError(
                "The local AI model returned malformed output "
                f"(the answer was cut off; it hit the token limit): {exc}"
            ) from exc
        raise AIProviderError(f"The local AI model returned malformed output: {exc}") from exc

    if not isinstance(parsed, dict):
        raise AIProviderError("The local AI model did not return a JSON object")

    usage = _Usage(
        prompt_tokens=int(payload.get("prompt_eval_count") or 0),
        completion_tokens=int(payload.get("eval_count") or 0),
    )
    return parsed, usage


def model_status() -> dict[str, object]:
    """Whether the model server is reachable and the configured model is installed.
    Used by the admin AI settings screen; never raises."""
    settings = get_settings()
    status: dict[str, object] = {
        "provider": "local",
        "model": settings.local_ai_model,
        "reachable": False,
        "model_installed": False,
        # ADR-235: the optional fast model; None when none is configured.
        "fast_model": settings.local_ai_fast_model or None,
        "fast_model_installed": None,
    }
    try:
        response = httpx.get(f"{settings.local_ai_base_url.rstrip('/')}/api/tags", timeout=5.0)
        if response.status_code == 200:
            status["reachable"] = True
            names = {m.get("name") for m in response.json().get("models", [])}
            wanted = settings.local_ai_model
            status["model_installed"] = wanted in names or f"{wanted}:latest" in names
            fast = settings.local_ai_fast_model
            if fast:
                status["fast_model_installed"] = fast in names or f"{fast}:latest" in names
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    return status


class LocalProvider(AIProvider):
    name = "local"

    def complete_json(
        self, *, task: str, prompt: str, schema: dict, max_tokens: int, model: str
    ) -> JSONResult:
        parsed, usage = _chat_json(prompt, schema, max_tokens=max_tokens, model=model)
        return JSONResult(
            data=parsed,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
        )
