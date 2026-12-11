from app.providers.base import (
    NormalizedResponse,
    ProviderAdapter,
    ProviderBadRequest,
    ProviderServerError,
    StreamChunk,
    parse_sse_data,
    post_json,
    stream_lines,
)

ANTHROPIC_VERSION = "2023-06-01"  # API version header Anthropic requires


class AnthropicAdapter(ProviderAdapter):
    """Anthropic Messages API.  base_url example: https://api.anthropic.com"""

    requires_api_key = True

    @staticmethod
    def _payload(request, provider_model: str) -> dict:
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
        return payload

    async def chat(self, request, *, base_url, provider_model, api_key, timeout_s):
        payload = self._payload(request, provider_model)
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

    async def stream(self, request, *, base_url, provider_model, api_key, timeout_s):
        payload = self._payload(request, provider_model) | {"stream": True}
        headers = {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION}
        input_tokens = None
        async for line in stream_lines(self.client, f"{base_url}/v1/messages", payload, headers, timeout_s):
            data = parse_sse_data(line)  # Anthropic sends "event: x" + "data: {...}" pairs; we read the data
            if data is None:
                continue
            kind = data.get("type")
            if kind == "message_start":
                input_tokens = int(data["message"]["usage"]["input_tokens"])
            elif kind == "content_block_delta" and data.get("delta", {}).get("type") == "text_delta":
                yield StreamChunk(text=data["delta"]["text"])
            elif kind == "message_delta":
                yield StreamChunk(
                    input_tokens=input_tokens,
                    output_tokens=int(data.get("usage", {}).get("output_tokens", 0)),
                    finish_reason=data.get("delta", {}).get("stop_reason"),
                )
            elif kind == "error":
                raise ProviderServerError("Anthropic stream error")
