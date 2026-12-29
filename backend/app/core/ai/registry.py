from app.core.ai.base import AIProvider
from app.core.ai.local_provider import LocalProvider

# ADR-228: Gemini retired; the local model server is the only provider.
_PROVIDERS: dict[str, type[AIProvider]] = {
    "local": LocalProvider,
}

KNOWN_PROVIDERS = tuple(_PROVIDERS)


def get_provider(name: str) -> AIProvider:
    provider_cls = _PROVIDERS.get(name)
    if provider_cls is None:
        raise ValueError(f"Unknown AI provider: {name}")
    return provider_cls()
