from app.providers.base import (
    NormalizedResponse,
    ProviderAdapter,
    ProviderBadRequest,
    ProviderServerError,
    post_json,
)

ANTHROPIC_VERSION = "2023-06-01"  # API version header Anthropic requires


class AnthropicAdapter(ProviderAdapter):
    """Anthropic Messages API.  base_url example: https://api.anthropic.com"""

    requires_api_key = True

    async def chat(self, request, *, base_url, provider_model, api_key, timeout_s):
        # Anthropic takes the system prompt as a separate field, not as a message
        system_parts = [m["content"] for m in request.messages if m["role"] == "system"]
        conversation = [m for m in request.messages if m["role"] != "system"]
        if not conversation:
            raise ProviderBadRequest("Anthropic needs at least one user message")

        payload = {
            "model": provider_model,
            "max_tokens": request.max_tokens,  # required by Anthropic
            "messages": conversation,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        if request.temperature is not None:
            payload["temperature"] = min(request.temperature, 1.0)  # Anthropic max is 1.0

        data = await post_json(
            self.client,
            f"{base_url}/v1/messages",
            payload,
            {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION},
            timeout_s,
        )
        try:
            text = "".join(
                block.get("text", "") for block in data["content"] if block.get("type") == "text"
            )
            usage = data["usage"]
            return NormalizedResponse(
                content=text,
                input_tokens=int(usage["input_tokens"]),
                output_tokens=int(usage["output_tokens"]),
                finish_reason=data.get("stop_reason"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderServerError("Unexpected Anthropic response shape") from exc