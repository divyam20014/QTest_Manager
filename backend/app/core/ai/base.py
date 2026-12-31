from abc import ABC, abstractmethod
from dataclasses import dataclass


class AIProviderError(RuntimeError):
    """Any model-side failure (unreachable, timed out, malformed output). The AI
    gateway retries it once, then the run fails with this message; it never
    becomes an unhandled 500."""

    retryable = True


class AITruncatedError(AIProviderError):
    """The answer hit its token budget and was cut off mid-JSON (ADR-235). The gateway
    retries it once with double the budget."""

    retryable = True


class AIModelMissingError(AIProviderError):
    """The configured model is not installed on the model server. Retrying cannot
    help, so the gateway fails the step at once."""

    retryable = False


@dataclass
class JSONResult:
    """One model answer: the parsed JSON object plus the token counts the model
    server reported."""

    data: dict
    prompt_tokens: int
    completion_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class AIProvider(ABC):
    """Provider-agnostic interface (ADR-045, ADR-228, ADR-229).

    One entry point: `complete_json` asks the model for a JSON object matching
    `schema` (a JSON Schema, generated from the capability's Pydantic model).
    Everything specific to a capability -- the prompt, the schema, checking
    the answer -- lives in app/services/ai/capabilities.py, and every call
    goes through the gateway in app/services/ai/runtime.py, which records and meters it.
    Implementations: the local model provider (Ollama), and external_provider.py for the few
    tasks that may leave the server (ADR-236)."""

    name: str

    @abstractmethod
    def complete_json(
        self, *, task: str, prompt: str, schema: dict, max_tokens: int, model: str
    ) -> JSONResult:
        """`task` names the capability step (for logs and test fakes); it does
        not change the request. `model` is the model to ask (ADR-235: the capability's
        tier decides it, see app/services/ai/model_choice.py)."""
