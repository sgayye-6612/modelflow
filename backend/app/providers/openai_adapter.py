from app.providers.base import (
    NormalizedResponse,
    ProviderAdapter,
    ProviderServerError,
    post_json,
)


class OpenAIAdapter(ProviderAdapter):
    """OpenAI Chat Completions API.  base_url example: https://api.openai.com/v1"""

    requires_api_key = True

    async def chat(self, request, *, base_url, provider_model, api_key, timeout_s):
        payload = {
            "model": provider_model,
            "messages": request.messages,
            # newer OpenAI models use max_completion_tokens instead of max_tokens
            "max_completion_tokens": request.max_tokens,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature

        data = await post_json(
            self.client,
            f"{base_url}/chat/completions",
            payload,
            {"Authorization": f"Bearer {api_key}"},
            timeout_s,
        )
        try:
            choice = data["choices"][0]
            usage = data["usage"]
            return NormalizedResponse(
                content=choice["message"].get("content") or "",
                input_tokens=int(usage["prompt_tokens"]),
                output_tokens=int(usage["completion_tokens"]),
                finish_reason=choice.get("finish_reason"),
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderServerError("Unexpected OpenAI response shape") from exc