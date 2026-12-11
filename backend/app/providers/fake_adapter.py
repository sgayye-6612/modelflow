from app.providers.base import (
    NormalizedRequest,
    NormalizedResponse,
    ProviderAdapter,
    ProviderServerError,
    post_json,
)


class FakeAdapter(ProviderAdapter):
    """Talks to our SIMULATED provider (fake-provider/server.py)."""

    async def chat(self, request, *, base_url, provider_model, api_key, timeout_s):
        payload = {
            "model": provider_model,
            "messages": request.messages,
            "max_tokens": request.max_tokens,
        }
        data = await post_json(
            self.client, f"{base_url}/v1/chat/completions", payload, {}, timeout_s
        )
        try:
            choice = data["choices"][0]
            usage = data["usage"]
            return NormalizedResponse(
                content=choice["message"]["content"],
                input_tokens=int(usage["prompt_tokens"]),
                output_tokens=int(usage["completion_tokens"]),
                finish_reason=choice.get("finish_reason"),
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderServerError("Unexpected response shape") from exc