from app.providers.base import (
    NormalizedResponse,
    ProviderAdapter,
    ProviderServerError,
    StreamChunk,
    parse_sse_data,
    post_json,
    stream_lines,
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

    async def stream(self, request, *, base_url, provider_model, api_key, timeout_s):
        payload = {"model": provider_model, "messages": request.messages,
                   "max_tokens": request.max_tokens, "stream": True}
        async for line in stream_lines(self.client, f"{base_url}/v1/chat/completions", payload, {}, timeout_s):
            data = parse_sse_data(line)
            if data is None:
                continue
            chunk = StreamChunk()
            if data.get("choices"):
                choice = data["choices"][0]
                chunk.text = (choice.get("delta") or {}).get("content") or ""
                chunk.finish_reason = choice.get("finish_reason")
            if data.get("usage"):
                chunk.input_tokens = int(data["usage"]["prompt_tokens"])
                chunk.output_tokens = int(data["usage"]["completion_tokens"])
            yield chunk
