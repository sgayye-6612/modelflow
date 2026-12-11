from app.core.http import http_client
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.base import ProviderAdapter
from app.providers.fake_adapter import FakeAdapter
from app.providers.ollama_adapter import OllamaAdapter
from app.providers.openai_adapter import OpenAIAdapter

# provider name (from the 'providers' table) -> adapter instance
_ADAPTERS: dict[str, ProviderAdapter] = {
    "fake": FakeAdapter(http_client),
    "ollama": OllamaAdapter(http_client),
    "openai": OpenAIAdapter(http_client),
    "anthropic": AnthropicAdapter(http_client),
}


def get_adapter(provider_name: str) -> ProviderAdapter | None:
    return _ADAPTERS.get(provider_name)
