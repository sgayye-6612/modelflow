"""Fast unit tests - no database, no Redis, no network."""
import json

import httpx
import pytest

from app.core.tokens import estimate_input_tokens
from app.db.models import ModelPricing
from app.pricing.calculator import calculate_cost_micros
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.base import (NormalizedRequest, ProviderAuthError, ProviderBadRequest, ProviderRateLimited,
                                ProviderServerError, raise_for_status)
from app.providers.ollama_adapter import OllamaAdapter
from app.providers.openai_adapter import OpenAIAdapter

REQ = NormalizedRequest(messages=[{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}], max_tokens=50)


def test_cost_rounds_up_and_uses_per_million_prices():
    price = ModelPricing(input_per_mtok_micros=1_000_000, output_per_mtok_micros=2_000_000)  # $1 / $2 per 1M
    assert calculate_cost_micros(price, 1_000_000, 0) == 1_000_000
    assert calculate_cost_micros(price, 1, 0) == 1  # 1 micro-dollar, never rounded down to 0
    assert calculate_cost_micros(price, 3, 12) == 27
    assert calculate_cost_micros(None, 100, 100) == 0


def test_token_estimate_grows_with_text():
    short = estimate_input_tokens([{"role": "user", "content": "hi"}])
    long = estimate_input_tokens([{"role": "user", "content": "hi " * 400}])
    assert 0 < short < long


@pytest.mark.parametrize("status,error", [
    (401, ProviderAuthError), (403, ProviderAuthError), (429, ProviderRateLimited),
    (500, ProviderServerError), (529, ProviderServerError), (400, ProviderBadRequest), (404, ProviderBadRequest),
])
def test_http_status_maps_to_our_error_types(status, error):
    with pytest.raises(error):
        raise_for_status(httpx.Response(status))


def test_bad_request_never_falls_back_or_opens_circuit():
    assert ProviderBadRequest.fallback_ok is False
    assert ProviderBadRequest.counts_for_breaker is False
    assert ProviderServerError.fallback_ok is True


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_openai_adapter_request_and_parsing():
    seen = {}

    def handler(req):
        seen["url"], seen["body"], seen["auth"] = str(req.url), json.loads(req.content), req.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 5, "completion_tokens": 2}})

    r = await OpenAIAdapter(_client(handler)).chat(REQ, base_url="https://api.openai.com/v1", provider_model="m",
                                                   api_key="sk-x", timeout_s=5)
    assert (r.content, r.input_tokens, r.output_tokens) == ("hi", 5, 2)
    assert seen["url"].endswith("/chat/completions") and seen["auth"] == "Bearer sk-x"
    assert seen["body"]["max_completion_tokens"] == 50


async def test_anthropic_adapter_moves_system_prompt_and_parses_usage():
    seen = {}

    def handler(req):
        seen["body"], seen["headers"] = json.loads(req.content), req.headers
        return httpx.Response(200, json={"content": [{"type": "text", "text": "yo"}],
                                         "usage": {"input_tokens": 7, "output_tokens": 3}, "stop_reason": "end_turn"})

    r = await AnthropicAdapter(_client(handler)).chat(REQ, base_url="https://api.anthropic.com", provider_model="m",
                                                      api_key="k", timeout_s=5)
    assert (r.content, r.input_tokens, r.output_tokens) == ("yo", 7, 3)
    assert seen["body"]["system"] == "be brief"
    assert all(m["role"] != "system" for m in seen["body"]["messages"])
    assert seen["headers"]["x-api-key"] == "k" and seen["headers"]["anthropic-version"]


async def test_anthropic_stream_parsing():
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 11}}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "lo"}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
    ]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    adapter = AnthropicAdapter(_client(lambda req: httpx.Response(200, text=body)))
    chunks = [c async for c in adapter.stream(REQ, base_url="https://x", provider_model="m", api_key="k", timeout_s=5)]
    assert "".join(c.text for c in chunks) == "Hello"
    assert chunks[-1].input_tokens == 11 and chunks[-1].output_tokens == 2


async def test_ollama_stream_parsing():
    lines = [{"message": {"content": "a"}, "done": False}, {"message": {"content": "b"}, "done": False},
             {"done": True, "prompt_eval_count": 4, "eval_count": 2, "done_reason": "stop"}]
    body = "\n".join(json.dumps(x) for x in lines)
    adapter = OllamaAdapter(_client(lambda req: httpx.Response(200, text=body)))
    chunks = [c async for c in adapter.stream(REQ, base_url="http://x", provider_model="m", api_key=None, timeout_s=5)]
    assert "".join(c.text for c in chunks) == "ab" and chunks[-1].output_tokens == 2


async def test_stream_error_before_first_chunk_is_a_normal_provider_error():
    adapter = OpenAIAdapter(_client(lambda req: httpx.Response(503, json={})))
    with pytest.raises(ProviderServerError):
        async for _ in adapter.stream(REQ, base_url="https://x", provider_model="m", api_key="k", timeout_s=5):
            pass
